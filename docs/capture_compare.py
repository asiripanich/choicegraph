"""Take the pictures of saved runs in the app that docs/ui-results.md shows: docs/ui-results.png, docs/ui-results-how.png,
docs/ui-distance-bands.png, docs/ui-chart-large.png and docs/ui-compare*.png.

    uv run --group browser python docs/capture_compare.py DATA OUT_DIR PROJECT [CHROMIUM]

DATA holds `region-5k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. The runs are those of docs/capture_scenarios.py, with forty draws of its study and twenty of one that varies the cost of driving
alone: they are made in PROJECT, a new folder that ends in the name that the app shows, in about 15 minutes on 4 cores. A PROJECT that is there
already is only photographed.
"""

import re
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from capture_scenarios import PROJECT, SCENARIOS, SEGMENT, STUDY
from playwright.sync_api import Page, sync_playwright

from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

FUEL = """\
description: and if only the price of fuel is uncertain?
runs: 20
scenarios: [free_transit]
vary:
  constants:
    costPerMile: {from: -20%, to: +50%}
"""
RUNS = (
    "run",
    f"run --scenario {','.join(SCENARIOS)}",
    "run --seeds 4 --name base_seeds",
    "run --scenario dearer_driving --seeds 4 --name dearer_seeds",
    "study fares_and_fuel --runs 40",
    "study fuel_only",
)


def make(project: Path, data: Path) -> None:
    for name, text in {
        "project.yaml": PROJECT,
        "local.yaml": f"inputs_dir: {data / 'region-5k'}\nskims_dir: {data}\n",
        "segments.yaml": SEGMENT,
        "studies/fares_and_fuel.yaml": STUDY,
        "studies/fuel_only.yaml": FUEL,
        **{f"scenarios/{name}.yaml": text for name, text in SCENARIOS.items()},
    }.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    for words in RUNS:
        subprocess.run([sys.executable, "-m", "choicegraph", *words.split()], cwd=project, check=True)


def pictures(page: Page, address: str, out: Path) -> None:
    def go(place: str) -> None:
        page.goto("about:blank")
        page.goto(address + place)

    def shoot(name: str) -> None:
        page.mouse.move(2, 815)
        page.wait_for_timeout(1500)  # numbers and boxes fade in
        page.screenshot(path=out / f"{name}.png")
        print(name)

    go("results?base=base")
    page.locator(".cresult:not(.cdim)").first.wait_for()
    shoot("ui-results")
    go("results?base=base&runs=dearer_driving,fast_transit&show=how")
    page.get_by_role("heading", name="Every step").wait_for()
    page.get_by_role("heading", name="Choice models").wait_for()
    shoot("ui-results-how")
    go("results?base=base_seeds&runs=dearer_seeds")
    page.locator(".cwho-head select").select_option("low_income_east_bay")
    page.locator(".cresult:not(.cdim)").first.wait_for()
    shoot("ui-compare")
    go("results?base=base_seeds&runs=dearer_seeds,fares_and_fuel")
    page.locator(".cbarrow select").select_option("moved")
    page.locator(".cresult:not(.cdim)").first.wait_for()
    page.locator(".cbarrow").evaluate("e => e.scrollIntoView({block: 'start'})")
    shoot("ui-compare-panels")
    counties(page, out, go)
    both = "results?base=base&runs=fares_and_fuel,fuel_only"
    for name, more in (("ui-compare-uncertain", ""), ("ui-compare-study", "&open=trip_mode_choice")):
        go(both + more)
        page.locator(".cresult:not(.cdim)").first.wait_for()
        shoot(name)
    go("results?base=base&runs=dearer_driving&open=workplace_location&view=values&d.workplace_location=0,60,10")
    page.get_by_text("50 to 60").wait_for()
    shoot("ui-distance-bands")
    page.get_by_role("button", name="Open large: workplace_location").click()
    page.wait_for_function("() => document.querySelector('[data-large]')")
    shoot("ui-chart-large")
    page.keyboard.press("Escape")
    go(f'{both}&open=trip_mode_choice&view=values&row=nest:["TRANSIT"]')
    page.locator("section.cevery-run").wait_for()
    row = page.locator(".cvalues .crow.copens", has_text=re.compile("^Transit")).first
    row.evaluate("e => { e.style.scrollMarginTop = '260px'; e.scrollIntoView({block: 'start'}); }")
    shoot("ui-compare-runs")


def counties(page: Page, out: Path, go: Callable[[str], None]) -> None:
    """The filter on where households live, with two of the nine counties ticked."""
    go("results?base=base&runs=dearer_driving")
    page.locator(".cresult:not(.cdim)").first.wait_for()
    page.get_by_role("button", name="Add a filter on households").click()
    page.get_by_placeholder("Find a column").fill("county")
    page.locator(".ccol-pick", has_text="county_id").first.click()
    for name in ("Alameda", "Contra Costa"):
        page.get_by_role("checkbox", name=re.compile(name)).check()
    page.get_by_text(re.compile("^Keeps [0-9]")).wait_for()
    page.wait_for_timeout(1500)
    page.locator(".cwho").screenshot(path=out / "ui-compare-filter.png")
    print("ui-compare-filter")


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not project.exists():
        make(project, data)
    app = App(Workspace(project), 0, token="pictures")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1360, "height": 820}, device_scale_factor=2)
        page.set_default_timeout(60_000)
        pictures(page, f"http://127.0.0.1:{app.port}/?token={app.token}#", out)
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
