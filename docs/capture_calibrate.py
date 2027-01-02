"""Take the pictures of a calibration in the app that docs/ui-run.md and docs/ui-results.md show (docs/ui-calibrat*.png).

    uv run --group browser python docs/capture_calibrate.py DATA OUT_DIR PROJECT [CHROMIUM]

DATA holds `region-5k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. PROJECT is a new folder that ends in the name that the app shows: the MTC starter with two calibrations, whose **targets are
made up** from what its own run gives. One is set up, started and accepted in the app as a user does it, and the other is stopped and carried on.
It takes about 4 minutes on 4 cores.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import polars as pl
from capture_ui import Camera, command, still
from playwright.sync_api import Locator, Page, sync_playwright

from choicegraph.ui.project_view import Workspace

PAGE = Path(__file__).parent / "calibration-targets.md"
WORK = "work_modes"
BY_CARS = "work_modes_by_cars"
ASKED = {
    "a car each": 2850,
    "fewer cars than workers": 840,
    "no car": 190,
}  # how many tours the made-up survey has of each group
FEW = 0.015  # a mode with a smaller share than this has no target


def shifted(modes: list[str], group: str) -> np.ndarray:
    """What the made-up survey has of each mode, for one in the model: more people who share a car or walk, fewer on a bike or by taxi."""

    def one(mode: str) -> float:
        transit = 1.5 if group == "no car" else 0.75
        starts = {"SHARED": 1.3, "WALK_": transit, "WALK": 1.45, "BIKE": 0.6, "TNC": 0.45, "TAXI": 0.45}
        return next((by for start, by in starts.items() if mode.startswith(start)), 1.0)

    return np.array([one(mode) for mode in modes])


def targets_by_cars(run: Path) -> str:
    """The CSV of targets: how each group goes to work in this run, changed, with how many were asked."""

    def table(name: str) -> pl.DataFrame:
        return pl.read_parquet(run / f"outputs/activitysim/final_{name}.parquet")

    homes = table("households").select("household_id", "auto_ownership", "num_workers")
    tours = table("tours").with_columns(pl.col("tour_type", "tour_mode").cast(pl.String))
    cars, workers = pl.col("auto_ownership"), pl.col("num_workers")
    group = pl.when(cars == 0).then(pl.lit("no car"))
    group = group.when(cars < workers).then(pl.lit("fewer cars than workers")).otherwise(pl.lit("a car each"))
    work = tours.filter(pl.col("tour_type") == "work").join(homes, on="household_id").with_columns(car_group=group)
    draws, lines = np.random.default_rng(4), ["car_group,tour_mode,target,n"]
    for name, asked in ASKED.items():
        counts = work.filter(pl.col("car_group") == name).group_by("tour_mode").len().sort("tour_mode")
        modes, now = counts["tour_mode"].to_list(), counts["len"].to_numpy() / counts["len"].sum()
        target = now * shifted(modes, name) * np.exp(draws.normal(0, 0.08, len(modes)))
        target /= target.sum()
        rows = zip(modes, target, now, strict=True)
        lines += [f"{name},{mode},{share - 0.00004:.4f},{asked}" for mode, share, had in rows if had >= FEW]
    return "\n".join(lines) + "\n"


def block(start: str) -> str:
    """The example file of the docs page that begins with this line."""
    text = PAGE.read_text(encoding="utf-8")
    at = text.index(start)
    return text[at : text.index("\n```", at)] + "\n"


def make(project: Path, data: Path) -> None:
    project.mkdir(parents=True)
    (project / "project.yaml").write_text("extends: activitysim/mtc\n", encoding="utf-8")
    local = f"inputs_dir: {data / 'region-5k'}\nskims_dir: {data}\n"
    (project / "local.yaml").write_text(local, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "choicegraph", "run", project.name], cwd=project.parent, check=True)
    folder = project / "calibrations" / BY_CARS
    folder.mkdir(parents=True)
    (folder / f"{BY_CARS}.csv").write_text(targets_by_cars(project / "runs/base"), encoding="utf-8")
    (folder / "calibration.yaml").write_text(block(f"# calibrations/{BY_CARS}/calibration.yaml"), encoding="utf-8")
    groups = project / "packages/activitysim/entities.yaml"
    groups.parent.mkdir(parents=True)
    groups.write_text(block("# packages/activitysim/entities.yaml"), encoding="utf-8")


def to_the_top(part: Locator, above: int = 16) -> None:
    part.evaluate(f"e => {{ e.style.scrollMarginTop = '{above}px'; e.scrollIntoView({{block: 'start'}}); }}")


def set_up(camera: Camera) -> None:
    """A calibration that is made in the app: its targets, what may move, and what it will do."""
    page = camera.page
    camera.go("run/calibrate", height=1010)
    page.get_by_role("button", name="+ New calibration").click()
    page.locator(".cs-list button", has_text="Tour mode choice").first.click()
    page.get_by_placeholder("tour_type == 'work'").fill("tour_type == 'work'")
    page.get_by_role("button", name="Use Tour mode choice").click()
    page.locator(".cs-table").wait_for()
    page.get_by_role("button", name=re.compile("coefficients in")).wait_for()
    page.wait_for_timeout(500)
    names = page.locator(".cs-table tr td:nth-child(1)").all_inner_texts()
    shares = page.locator(".cs-table tr td:nth-child(2)").all_inner_texts()
    boxes = page.locator("input[data-target]")
    for n, share in enumerate(wanted(names, [float(share.strip().rstrip("%")) for share in shares])):
        boxes.nth(n).fill(f"{share:g}")
        boxes.nth(n).blur()
    page.get_by_role("textbox", name="Name").fill(WORK)
    page.locator(".csetup").evaluate("e => e.scrollTo(0, 0)")
    page.mouse.move(2, 1007)
    camera.shoot("ui-calibrate-new")
    page.get_by_role("button", name="Which of them").first.click()
    page.locator(".cs-pattern").first.wait_for()
    moves = page.get_by_role("region", name="Coefficients to adjust")
    to_the_top(moves)
    page.wait_for_timeout(700)
    box, wide = moves.bounding_box(), 1200
    assert box is not None
    clip = {"x": (1360 - wide) / 2, "y": box["y"] - 16, "width": wide, "height": 570}
    page.screenshot(path=camera.out / "ui-calibrate-moves.png", clip=clip)
    print("ui-calibrate-moves")
    page.get_by_role("button", name="Done").click()
    page.get_by_role("button", name="Make the calibration").click()
    page.get_by_text("Ready.").wait_for()
    page.get_by_role("button", name="Start it").click()
    page.get_by_text("Coefficients to adjust").first.wait_for()
    page.set_viewport_size({"width": 1360, "height": 1000})
    page.locator(".cloop li").nth(2).wait_for()  # it has read what it will do
    camera.shoot("ui-calibrate-plan")


def wanted(names: list[str], now: list[float]) -> list[float]:
    """Targets in percent for these modes: more people who share a car, walk or ride, and fewer who drive alone, who take what is left."""

    def one(name: str) -> float:
        starts = {"Shared car": 1.13, "Walk": 1.17, "Drive": 0.75, "Bike": 0.8}
        return next((by for start, by in starts.items() if name.startswith(start)), 0.95)

    targets = [round(share * one(name), 1) for name, share in zip(names, now, strict=True)]
    alone = names.index("Drive alone")
    targets[alone] = 0.0
    targets[alone] = round(100 - sum(targets), 1)
    return targets


def passes(page: Page, most: int) -> Locator:
    """Wait until this many passes are over and the next one looks for its numbers."""
    over, now = page.locator(".cgoing li:not(.on)"), page.locator(".cgoing li.on", has_text="new coefficients")
    over.nth(most - 1).wait_for(timeout=240_000)
    now.wait_for(timeout=60_000)
    return now


def while_it_goes(camera: Camera, workspace: Workspace) -> None:
    """One that is started, stopped in its fourth pass, carried on and read."""
    page, runner = camera.page, workspace.runner
    camera.go("run/calibrate", height=850)
    page.locator(".cpick button", has_text=BY_CARS).click()
    page.get_by_role("button", name="Start the calibration").click()
    passes(page, 3)
    with still(runner.job.proc.pid):
        camera.shoot("ui-calibrate")
    page.get_by_role("button", name="Stop", exact=True).first.click()
    page.locator(".cgo").wait_for()
    camera.shoot("ui-calibrate-stopped")
    page.get_by_role("button", name=re.compile("^Carry on")).click()
    page.get_by_role("button", name="See the report").wait_for(timeout=600_000)


def the_report(camera: Camera) -> None:
    page = camera.page
    camera.go(f"results?base={BY_CARS}", height=1140)
    page.locator(".vbig").wait_for()
    page.get_by_role("heading", name="Choice models").wait_for()
    camera.shoot("ui-calibration")
    page.set_viewport_size({"width": 1360, "height": 1400})
    targets = page.get_by_role("region", name="Targets")
    targets.get_by_role("button", name="Bike", exact=True).last.click()
    targets.locator(".vdetail").wait_for()
    page.wait_for_timeout(700)
    targets.screenshot(path=camera.out / "ui-calibration-row.png")
    changed = page.get_by_role("region", name="What it changed")
    changed.get_by_role("button", name=re.compile("^Shared ride: Household has no car")).click()
    changed.locator(".vcells").wait_for()
    page.wait_for_timeout(700)
    changed.screenshot(path=camera.out / "ui-calibration-changed.png")
    print("ui-calibration-row, ui-calibration-changed")


def accepted(camera: Camera) -> None:
    """The one made in the app, run to its end, with its numbers in the project."""
    page = camera.page
    camera.go(f"results?base={WORK}", height=900)
    page.get_by_role("button", name="Accept these coefficients").click()
    page.get_by_text("Accepted.").wait_for()
    camera.go("activitysim.tour_mode_choice", height=900)
    page.get_by_role("button", name="Show changes").click()
    camera.shoot("ui-calibrate-accepted")


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    # taken before, the pictures left their calibrations in the project
    if (project / "calibrations" / WORK).exists():
        shutil.rmtree(project)
    if not project.exists():
        make(project, data)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_context(device_scale_factor=2).new_page()
        page.set_default_timeout(20_000)
        camera = Camera(page, out)
        workspace = camera.serve(project)
        set_up(camera)
        while_it_goes(camera, workspace)
        the_report(camera)
        command(project, "calibrate", WORK).wait()
        accepted(camera)
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
