"""Take the pictures of the browser app that need a survey, or a small city of our own: docs/ui-estimate*.png of docs/ui-estimate.md,
docs/ui-help.png of docs/ui-help.md, and docs/ui-summary.png, docs/ui-summary-new.png and docs/ui-segment-change.png of docs/ui-summaries.md.

    uv run --group browser python docs/capture_city.py OUT_DIR [CHROMIUM]

CHROMIUM is a browser to use instead of Playwright's own. The city is the one of the tests (tests/data/city), so nothing is downloaded, and its survey
is made up: 1,200 households whose tours chose by a model in which money counts for more than in the city's own. It takes a minute.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import polars as pl
import yaml
from capture_ui import Camera
from playwright.sync_api import Locator, Page, sync_playwright

import choicegraph as cg
from choicegraph.core.settings.project_decl import ProjectDecl

sys.path.insert(0, str(Path(__file__).parents[1] / "tests"))
from surveydata import make_city, make_survey

HELD = """\
parameters:
- {name: b_cost, rows: {tour_mode: [b_cost]}, group: one}
fixed:   # numbers of a study elsewhere
  tour_mode: ['asc[*/ferry]', 'asc[*/bus]', 'wtp_ivt[bus]', wtp_xfer, wtp_auto_time]
"""
FARES = {  # what the scenario of the summaries changes in the city's data
    "seed: int = 7\n": "seed: int = 7, fares: float = 1.0\n",
    "world.use_skims(_skims(dist)": "world.use_skims(_skims(dist, fares)",
    "def _skims(dist):": "def _skims(dist, fares=1.0):",
    "return Skims(ZONES, mats)": 'return Skims(ZONES, {k: m * fares if k[0].endswith("_fare") else m for k, m in mats.items()})',
}


def replaced(file: Path, changes: dict[str, str]) -> None:
    text = file.read_text(encoding="utf-8")
    for old, new in changes.items():
        assert old in text, old
        text = text.replace(old, new)
    file.write_text(text, encoding="utf-8")


def surveyed(folder: Path) -> Path:
    """The city, and beside it the survey of a city where money counts for more."""
    truth = cg.Project(ProjectDecl.load(make_city(folder / "truth", 1200)))
    truth.run_package("travel")
    tours = truth.view("tours").select("tour_id", "person", "purpose", "period", mode_said="tour_mode")
    city = make_city(folder / "city", 1200)
    replaced(city / "packages/travel/models/tour_mode.csv", {"b_cost,,-0.35": "b_cost,,-0.15"})
    survey = make_survey(
        folder / "travel_survey", truth, tours.with_columns(pl.col("mode_said").cast(pl.String)), ", mode_said"
    )
    replaced(survey / "project.yaml", {"name: survey": "name: travel_survey"})
    return city


def whole(camera: Camera, name: str) -> None:
    """The page from its top to its end."""
    page = camera.page
    page.locator(".csetup").evaluate("e => e.scrollTo(0, 0)")
    more = page.locator(".csetup").evaluate("e => e.scrollHeight - e.clientHeight")
    size = page.viewport_size
    assert size is not None
    page.set_viewport_size({"width": size["width"], "height": size["height"] + max(0, more)})
    page.mouse.move(2, 400)
    camera.shoot(name)


def part(page: Page, where: Locator, path: Path) -> None:
    """One part of a page, with some of what is around it."""
    where.scroll_into_view_if_needed()
    page.wait_for_timeout(700)
    box = where.bounding_box()
    assert box is not None
    clip = {"x": box["x"] - 14, "y": box["y"] - 14, "width": box["width"] + 28, "height": box["height"] + 20}
    page.screenshot(path=path, clip=clip)
    print(path.stem)


def helped(camera: Camera) -> None:
    """The Help panel beside the result, with the pictures of its videos from this folder."""
    page, pictures = camera.page, Path(__file__).parent / "_static/video"
    page.route("https://cg.amarin.dev/**", lambda r: r.fulfill(path=pictures / r.request.url.rsplit("/", 1)[-1]))
    page.get_by_role("button", name="Help").click()
    page.wait_for_function("() => document.querySelector('.help img').naturalWidth > 0")
    page.mouse.move(2, 400)
    camera.shoot("ui-help")
    page.get_by_role("button", name="Close").click()


def estimation(camera: Camera, city: Path) -> None:
    """From the survey to the fitted numbers, and what a parameters file keeps from being fitted."""
    page = camera.page
    camera.serve(city)
    camera.go("run/estimate", height=600)
    page.get_by_role("button", name="+ New estimation").click()
    page.get_by_label("Add a model").select_option(label="Tour mode")
    page.get_by_label("What people chose").select_option("tours.mode_said")
    page.get_by_role("textbox", name="Name").fill("modes")
    camera.shoot("ui-estimate-new")
    page.get_by_role("button", name="Make the estimation").click()
    page.get_by_text("Ready.").wait_for()
    page.get_by_role("button", name="+ Keep a number as it is").click()
    page.get_by_role("button", name="Which of them").click()
    stays = page.get_by_role("region", name="What stays")
    stays.locator(".cs-chip", has_text=re.compile("ferry", re.I)).click()
    page.wait_for_timeout(1200)
    whole(camera, "ui-estimate")
    page.get_by_role("button", name="Start the fit").click()
    page.get_by_role("button", name=re.compile("^Accept")).wait_for(timeout=120_000)
    page.set_viewport_size({"width": 1360, "height": 700})
    helped(camera)
    page.wait_for_timeout(700)
    whole(camera, "ui-estimate-result")
    (city / "packages/travel/models/tour_mode.parameters.yaml").write_text(HELD, encoding="utf-8")
    asked = city / "estimations/modes/estimation.yaml"
    settings = {k: v for k, v in yaml.safe_load(asked.read_text(encoding="utf-8")).items() if k != "parameters"}
    asked.write_text(yaml.safe_dump({**settings, "fixed": {"tour_mode": "b_pass"}}), encoding="utf-8")
    camera.serve(city)
    camera.go("estimation/modes", height=1400)
    page.get_by_role("button", name="Set-up").or_(page.get_by_role("tab", name="Set-up")).first.click()
    stays.get_by_text("Fit it", exact=True).first.wait_for()
    part(page, stays, camera.out / "ui-estimate-held.png")


def summaries(camera: Camera, folder: Path) -> None:
    """A summary of the project's own, two runs in it, and a segment that gets another name."""
    page, city = camera.page, make_city(folder / "city", 4000)
    replaced(
        city / "project.yaml",
        {"  firms: 2000\n": "  firms: 2000\n  fares: 1.0              # transit fares, times this\n"},
    )
    replaced(city / "data.py", FARES)
    (city / "scenarios").mkdir()
    half = "description: transit fares halved\noptions:\n  fares: 0.5\n"
    (city / "scenarios/half_fares.yaml").write_text(half, encoding="utf-8")
    for words in (["run"], ["run", "--scenario", "half_fares"]):
        subprocess.run([sys.executable, "-m", "choicegraph", *words], cwd=city, check=True, stdout=subprocess.DEVNULL)
    camera.serve(city)
    camera.go("summary", height=1200)
    page.get_by_label("The rows of").select_option("tours")
    page.get_by_label("The share of each").select_option("tour_mode")
    page.get_by_label("Within each", exact=True).last.select_option("income_group")
    page.get_by_label("Name").fill("mode_by_income")
    page.get_by_label("What it is").fill("how each income group travels")
    page.evaluate("document.activeElement.blur()")
    page.mouse.move(5, 900)
    camera.shoot("ui-summary-new")
    page.get_by_role("button", name="Save the summary").click()
    page.wait_for_timeout(1200)
    camera.go("results?base=base&runs=half_fares&open=mode_by_income", height=950)
    page.get_by_role("article", name="mode_by_income").wait_for()
    camera.shoot("ui-summary")
    camera.go("results?base=base&runs=half_fares&f.households=income%20%3C%2060000", height=650)
    page.get_by_role("button", name="Save as segment").click()
    page.get_by_label("Segment name").fill("poor")
    page.get_by_role("button", name="Save segment").click()
    page.get_by_role("button", name="Change the segment poor").click()
    page.get_by_label("Segment name").fill("low_income")
    page.get_by_label("What it is").fill("under $60,000 a year")
    page.wait_for_timeout(700)
    page.evaluate("document.activeElement.blur(); document.querySelector('.main').scrollTop = 0")
    camera.shoot("ui-segment-change")


def main(out: Path, chromium: str | None = None) -> None:
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_context(device_scale_factor=2).new_page()
        page.set_default_timeout(20_000)
        camera, folder = Camera(page, out), Path(tmp).resolve()
        estimation(camera, surveyed(folder / "estimation"))
        summaries(camera, folder / "summaries")
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), *sys.argv[2:3])
