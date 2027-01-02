"""Take the pictures of docs/compare-specifications.md (docs/ui-specification*.png).

    uv run python docs/capture_specifications.py --make PROJECT
    uv run --group browser --with pillow python docs/capture_specifications.py PROJECT OUT_DIR [CHROMIUM]

--make writes PROJECT, and the survey beside it, once examples/brisbane/build.py has made the example's data: the example with its ways by car in no nest, and five
specifications of `modes` beside that, each fitted to the survey (WAYS). About 15 minutes on 4 cores, and 1 GB. The specification
`car_nest` is the example's own model. CHROMIUM is a browser to use instead of Playwright's own. Taking the pictures changes nothing.
"""

import shutil
import subprocess
import sys
import threading
from pathlib import Path

CITY = Path(__file__).resolve().parents[1] / "examples/brisbane"
MODEL = "activitysim/models/tour_mode_choice"
NEST = "type: nested_logit", "nests:\n  by_car: car\n"
RIDE = "- p.ride_work * (ride * for_work)\n- p.ride_other * (ride * (not for_work))\n"
ONE = "- p.ride_work * ride\n"
LOG = "- p.ride_work * (log(1 + ride) * for_work)\n- p.ride_other * (log(1 + ride) * (not for_work))\n"
# of each specification: what it is, the nest that it puts in, how it writes a minute on the way, and the coefficients it does without
WAYS = {
    "car_nest": ("The four ways by car in a nest", "by_car: car", RIDE, ()),
    "car_nest_one_minute": ("The nest, and one number for a minute", "by_car: car", ONE, ("ride_other",)),
    "one_minute": ("One number for a minute on board, work or not", "", ONE, ("ride_other",)),
    "transit_nest": ("Bus, train and ferry in a nest", "by_transit: by_line", RIDE, ()),
    "log_minutes": ("Long rides matter less by the minute", "", LOG, ()),
}


def without(path: Path, *names: str) -> None:
    """The CSV without the rows of these coefficients."""
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(row for row in rows if row.split(",")[0] not in names), encoding="utf-8")


def changed(path: Path, *edits: tuple[str, str]) -> None:
    text = path.read_text(encoding="utf-8")
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f"{path}: {old!r} is there {text.count(old)} times, and not once")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def make(project: Path) -> None:
    def estimate(*words: str) -> None:
        subprocess.run([sys.executable, "-m", "choicegraph", "estimate", "modes", str(project), *words], check=True)

    for name, to in (("project", project), ("survey", project.parent / "survey")):
        shutil.copytree(CITY / name, to, ignore=shutil.ignore_patterns("runs", "scenarios", "inputs"))
        (to / "inputs").symlink_to(CITY / name / "inputs")
    spec = project / f"packages/{MODEL}.yaml"
    said = spec.read_text(encoding="utf-8")
    nest = said[said.index("nests:") : said.index("labels:")]
    changed(spec, ("type: nested_logit", "type: mnl"), (nest, ""))
    without(spec.with_suffix(".csv"), "mu")
    without(project / "coefficients/tour_mode_choice.csv", "mu")
    estimate()
    estimate("--accept")
    for name, (what, members, minutes, gone) in WAYS.items():
        estimate("--new", name)
        folder = project / "estimations/modes/specifications" / name
        (folder / "specification.yaml").write_text(f"description: {what}\n", encoding="utf-8")
        edits = [(RIDE, minutes)] if minutes != RIDE else []
        if members:
            edits += [("type: mnl", "type: nested_logit"), ("labels:\n", f"nests:\n  {members}\nlabels:\n")]
        changed(folder / f"{MODEL}.yaml", *edits)
        table = folder / f"{MODEL}.csv"
        without(table, *gone)
        if members:
            columns = table.read_text(encoding="utf-8").splitlines()[0].split(",")
            row = {"name": "mu", "index": members.split(":")[0], "value": "0.8"}
            with table.open("a", encoding="utf-8") as file:
                file.write(",".join(row.get(column, "") for column in columns) + "\n")
        estimate("--specification", name)
    estimate("--compare")


def pictures(project: Path, out: Path, chromium: str | None = None) -> None:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    from choicegraph.ui.project_view import Workspace
    from choicegraph.ui.server import App

    server = App(Workspace(project), token="pictures")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1100, "height": 1500}, device_scale_factor=1.5)

        def keep(name: str, **box) -> None:
            page.mouse.move(0, 0)
            page.wait_for_timeout(800)
            path = out / f"{name}.png"
            page.screenshot(path=path, **box)
            Image.open(path).convert("RGB").quantize(128, dither=Image.Dither.NONE).save(path, optimize=True)
            print(f"{name}: {path.stat().st_size / 1000:.0f} kB")

        def around(first: str, last: str, high: float) -> dict:
            """From the top of the card with one part of the page to the bottom of the card with another, up to a height."""
            a, b = (page.locator("section.card", has=page.locator(part)).first.bounding_box() for part in (first, last))
            assert a is not None and b is not None
            top = a["y"] - 12
            box = {"x": a["x"] - 12, "y": top, "width": a["width"] + 24}
            return {"clip": box | {"height": min(b["y"] + b["height"] + 12 - top, high)}, "full_page": True}

        page.goto(f"http://127.0.0.1:{server.port}/?token=pictures#estimation/modes")
        page.get_by_role("button", name="Specifications").click()
        page.get_by_role("button", name="car_nest", exact=True).click()
        page.get_by_role("heading", name="car_nest beside").wait_for(timeout=120_000)
        page.locator(".sp-num").last.wait_for(timeout=120_000)
        keep("ui-specifications", **around(".sp-list", ".sp-diff", 1240))
        page.get_by_role("button", name="Write it to the project…").click()
        page.locator(".sp-after").first.wait_for(timeout=120_000)
        keep("ui-specification-write", **around(".sp-ways", ".sp-ways", 900))
        page.set_viewport_size({"width": 1100, "height": 640})
        page.goto(
            f"http://127.0.0.1:{server.port}/?token=pictures#estimation/modes/car_nest/activitysim.tour_mode_choice"
        )
        page.reload()
        page.get_by_role("button", name="Nests").wait_for(timeout=120_000)
        keep("ui-specification-terms")
        browser.close()
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    if sys.argv[1] == "--make":
        make(Path(sys.argv[2]).resolve())
    else:
        pictures(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), *sys.argv[3:4])
