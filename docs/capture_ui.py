"""Take the pictures of the app that docs/ui.md, docs/ui-start.md, docs/ui-model.md, docs/ui-scenarios.md, docs/ui-studies.md, docs/ui-run.md, docs/ui-results.md,
docs/import-check.md and docs/cli.md show. docs/capture_app.py says which these are, and which script takes the others.

    uv run --group browser python docs/capture_ui.py DATA OUT_DIR [CHROMIUM]

DATA is the folder of ActivitySim's prototype_mtc data (land_use.csv, households.csv, persons.csv, skims.omx), and CHROMIUM a
browser to use instead of Playwright's own. It makes a project `my_region` that extends the MTC starter, opens it in the app and
clicks to each screen, so the pictures can be made again when the app changes. The runs of the Run tab are those of a copy of
examples/mtc/loop, whose inputs must be there (its README): four runs, about 6 minutes on 4 cores. The study is of `my_region`: 43
runs, about 3 minutes.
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
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import polars as pl
from playwright.sync_api import Page, sync_playwright

from choicegraph.chat import claude_desktop
from choicegraph.ui import open_folder
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

LOOP = Path(__file__).parent.parent / "examples" / "mtc" / "loop"
MODELS = LOOP.parents[2] / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models"
CONFIGS = LOOP.parents[2] / "tests/data/asim_configs/prototype_mtc"
SEGMENTS = LOOP.parent / "shares"
SLICE = LOOP.parents[2] / "tests/data/mtc"
SPEC = MODELS / "atwork_subtour_destination.yaml"
TO_THE_TOP = "e => { e.style.scrollMarginTop = '52px'; e.scrollIntoView({block: 'start'}); }"  # under the table's head


def command(project: Path, *words: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "choicegraph", *words], cwd=project, stdout=subprocess.DEVNULL, start_new_session=True
    )


def new(folder: Path, name: str, data: Path, settings: str = "sample: 200\n") -> Path:
    command(folder, "new", name, "--extends", "mtc").wait()
    for file in ("land_use.csv", "households.csv", "persons.csv", "skims.omx"):
        shutil.copy(data / file, folder / name / "inputs" / file)
    with (folder / name / "project.yaml").open("a", encoding="utf-8") as f:
        f.write(f"name: {name}\n{settings}")
    return folder / name


class Camera:
    def __init__(self, page: Page, out: Path, width: int = 1360):
        self.page, self.out, self.width, self.address = page, out, width, ""

    def serve(self, project: Path) -> Workspace:
        workspace = Workspace(project)
        app = App(workspace, 0, token="t0ken")
        threading.Thread(target=app.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{app.port}/?token={app.token}#"
        return workspace

    def go(self, place: str, height: int = 820) -> None:
        self.page.set_viewport_size({"width": self.width, "height": height})
        self.page.goto("about:blank")
        self.page.goto(self.address + place)
        self.page.get_by_text(re.compile("problems? found")).first.wait_for(state="attached")  # a phone hides it

    def screen(self) -> bytes:
        self.page.get_by_text(re.compile("^Checking")).first.wait_for(state="hidden")
        self.page.wait_for_timeout(700)  # colours and boxes fade in
        return self.page.screenshot()

    def shoot(self, name: str) -> None:
        (self.out / f"{name}.png").write_bytes(self.screen())
        print(name)

    def side_by_side(self, name: str, screens: list[bytes]) -> None:
        """One picture of several screens of a phone."""
        images = "".join(f'<img src="data:image/png;base64,{b64encode(screen).decode()}">' for screen in screens)
        look = f"body {{ margin: 0 }} div {{ display: flex; gap: 32px }} img {{ width: {self.width}px; outline: 1px solid #c9c7d1; outline-offset: -1px }}"
        self.page.set_viewport_size({"width": len(screens) * (self.width + 32) - 32, "height": 800})
        self.page.set_content(f"<style>{look}</style><div>{images}</div>")
        self.page.locator("div").screenshot(path=self.out / f"{name}.png")
        print(name)


def disk_space(camera: "Camera", data: Path, folder: Path) -> None:
    """The Disk space page of a project with a base run that keeps its checkpoints, a scenario's run, and a run that failed."""
    folder.mkdir()
    project = new(folder, "disk_region", data, settings="")
    (project / "scenarios").mkdir(exist_ok=True)
    (project / "scenarios" / "dearer_fuel.yaml").write_text("constants: {costPerMile: 30}\n", encoding="utf-8")
    for words in (("--checkpoint", "all"), ("--scenario", "dearer_fuel"), ("--name", "first_try")):
        command(project, "run", *words).wait()
    record = project / "runs" / "first_try" / "run.json"
    meta = json.loads(record.read_text(encoding="utf-8"))
    record.write_text(json.dumps({**meta, "status": "failed"}), encoding="utf-8")
    camera.serve(project)
    camera.go("project/disk", height=760)
    camera.page.get_by_role("checkbox", name=re.compile("failed or stopped")).check()
    camera.page.get_by_role("checkbox", name=re.compile("Tables and choices")).check()
    camera.page.get_by_role("button", name=re.compile(r"Free (about )?\d")).wait_for()
    camera.shoot("ui-project-disk")


def month_of_changes(project: Path) -> None:
    """A change log as two people fill it in a month: in the app, by hand, and with a calibration that was accepted."""
    from choicegraph.core.editing import change_log

    now, settings = ["", ""], project / "project.yaml"
    was = change_log._now, change_log.who
    change_log._now, change_log.who = lambda: now[0], lambda root: now[1]  # type: ignore[assignment]

    def change(when: str, who: str, how: str, before: str, after: str, note: str = "", file: Path = settings) -> None:
        now[:] = when, who
        with change_log.written(project, how, note):
            text = file.read_text(encoding="utf-8") if file.exists() else ""
            assert before in text, before
            file.write_text(text.replace(before, after, 1), encoding="utf-8")

    found = """
coefficients:
  tour_mode_choice:
    coef_ivt[work]: -0.021
    coef_ivt[school]: -0.019
  auto_ownership:
    coef_density_0_10_no_workers[1]: -0.25
"""
    app, hand = change_log.APP, change_log.BY_HAND
    now[:] = "2026-12-01T09:00:00Z", "Ben"
    change_log.of(project).look()
    change("2026-12-04T10:47:00Z", "Ben", app, "activitysim/mtc\n", "activitysim/mtc\nmethod: eet\n")
    change("2026-12-04T10:58:00Z", "Ben", app, "method: eet", "seed: 7\nmethod: eet")
    change(
        "2026-12-04T11:02:00Z", "Ben", app, "", "costPerMile: 21\n", "Fuel price of 2026", project / "constants.yaml"
    )
    change("2026-12-11T16:18:00Z", "Ana", change_log.CALIBRATED, "\n# coefficients:", f"{found}\n# coefficients:")
    steps = "\nsteps:\n  workplace_location: {shadow_pricing: null}\n\n# steps:"
    change("2026-12-17T15:40:00Z", "Ben", hand, "\n# steps:", steps)
    change("2026-12-28T10:05:00Z", "Ana", app, "seed: 7", "seed: 11")
    change("2026-12-28T10:32:00Z", "Ana", app, "coef_ivt[work]: -0.021", "coef_ivt[work]: -0.0225")
    change_log._now, change_log.who = was


def who_changed_what(camera: "Camera", data: Path, folder: Path) -> None:
    """The Change log page, with the question before the project goes back."""
    folder.mkdir()
    project = new(folder, "region", data, settings="")
    month_of_changes(project)
    camera.serve(project)
    camera.go("project/log", height=860)
    camera.page.locator(".lentry", has_text="shadow_pricing").get_by_text("Go back…").click()
    camera.page.get_by_role("button", name="The whole project").wait_for()
    camera.shoot("ui-project-log")
    camera.go("project/simulation", height=760)
    camera.page.get_by_role("button", name="Show changes").click()
    camera.page.get_by_label("All of tour_mode_choice").check()
    camera.page.get_by_role("button", name=re.compile("^Make these")).click()
    camera.page.get_by_label("A name for them, if you like").fill("Calibrated to 2026")
    camera.shoot("ui-new-defaults")


def type_number(page: Page, label: str, number: str) -> None:
    page.wait_for_timeout(500)  # the page may still be reading the files again after the last edit
    page.get_by_role("textbox", name=label).first.fill(number)
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)


def models(camera: Camera) -> None:
    """The screens that only read."""
    page = camera.page
    camera.go("activitysim.tour_mode_choice")
    page.get_by_role("button", name=re.compile("^A car for every worker")).click()
    camera.shoot("ui")
    page.emulate_media(color_scheme="dark")
    camera.go("activitysim.tour_mode_choice")
    page.get_by_role("button", name="Light or dark").click()
    camera.shoot("ui-dark")
    page.emulate_media(color_scheme="light")
    camera.go("activitysim.tour_mode_choice")
    page.get_by_role("button", name=re.compile("^Travel time and cost")).click()
    page.get_by_role("button", name="ivt: show what it is", exact=True).click()
    page.get_by_role("button", name=re.compile("^Travel time and cost")).evaluate(TO_THE_TOP)
    page.mouse.move(0, 0)  # what is under it now would show as pointed at
    camera.shoot("ui-names")
    camera.go("activitysim.tour_mode_choice", height=850)
    page.get_by_role("button", name=re.compile(r"^Nests")).click()
    camera.shoot("ui-nests")
    camera.go("activitysim.auto_ownership")
    page.get_by_role("button", name=re.compile(r"^Alternatives")).click()
    camera.shoot("ui-option-formula")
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
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()
    camera.go("activitysim.free_parking")
    page.get_by_role("button", name="More about this step").click()
    page.get_by_role("button", name="Move up").click()
    page.get_by_role("button", name="1 problem found").wait_for()
    camera.go("activitysim.school_location")
    page.get_by_role("button", name=re.compile("^Settings")).click()
    type_number(page, "Iterations at most", "20")
    page.get_by_text("2 things changed").wait_for(timeout=5000)
    page.get_by_role("button", name="More about this step").click()
    camera.shoot("ui-steps")
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()
    camera.go("activitysim.workplace_location", height=760)
    page.get_by_role("button", name=re.compile("^Settings")).click()
    type_number(page, "Zones sampled for each person", "50")
    page.get_by_text("was 30").wait_for()
    camera.shoot("ui-step-settings")
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()
    camera.go("activitysim.cdap", height=760)
    page.get_by_role("button", name=re.compile("^Interactions")).click()
    page.get_by_role("button", name="Add a coefficient").click()
    new = page.get_by_role("group", name="A new coefficient")
    new.get_by_label("All of them choose").select_option("H")
    for n, who in enumerate(("1", "7", "8"), start=1):  # a worker, a school child and a preschool child
        new.get_by_label(f"Person {n}").select_option(who)
    new.get_by_label("Adds to the utility").fill("0.6")
    new.scroll_into_view_if_needed()
    camera.shoot("ui-together")
    new.get_by_role("button", name="Cancel").click()
    camera.go("project/tables/persons", height=760)
    page.get_by_role("button", name="age", exact=True).click()
    limit = page.get_by_role("group", name="Settings of age").locator(".srow", has_text="At most")
    limit.get_by_role("textbox").fill("110")
    page.keyboard.press("Enter")
    page.get_by_text("was 120").wait_for()
    camera.shoot("ui-tables")
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()


OTHER_NAMES = {
    "HHID": "hh_id", "TAZ": "home_taz", "PERSONS": "hh_size", "income": "hh_income", "workers": "n_workers", "VEHICL": "cars",
    "HHT": "hh_type",
}  # fmt: skip


def assistant(camera: Camera, project: Path) -> None:
    """The page Connect to AI, with an empty folder in place of the settings of the Claude desktop app."""
    with tempfile.TemporaryDirectory() as claude:
        its, claude_desktop.folder = claude_desktop.folder, lambda: Path(claude)
        camera.go("project/ai", height=800)
        camera.page.get_by_role("button", name="Connect", exact=True).click()
        camera.page.get_by_text("choicegraph is in Claude’s settings").wait_for()
        camera.shoot("ui-connect-to-ai")
        claude_desktop.folder = its


# the movements of the mascot in the corner (gumbel.js), and what each tells
MOVES = {
    "rest": "At rest", "reads": "Reads your project", "thinks": "Thinks", "points": "Looks where the AI points", "runs": "A run goes on",
    "done": "The run is done", "clear": "A clear change", "chance": "Could be chance", "failed": "A run failed", "waits": "Waits for your Save",
}  # fmt: skip
GUMBELS = """async ([moves, css]) => {
  const { html, render } = await import("/static/vendor/preact-htm.js"), { Gumbel } = await import("/static/gumbel.js");
  const box = document.createElement("div"); box.id = "moves"; document.body.append(box);
  const style = document.createElement("style"); style.textContent = css; document.head.append(style);
  render(moves.map(([does, says]) => html`<figure class="chat-note"><${Gumbel} does=${does} /><figcaption>${says}</figcaption></figure>`), box);
}"""
GRID = """#moves { position: fixed; inset: 0; z-index: 99; display: grid; grid-template-columns: repeat(5, 1fr); gap: 20px 12px; padding: 24px; background: #fff; }
#moves figure { position: static; display: block; margin: 0; max-width: none; text-align: center; } #moves svg { width: 96px; height: 96px; overflow: visible; }
#moves figcaption { margin-top: 10px; font: 500 14px Inter, sans-serif; color: #1b1426; }"""


def gumbel(camera: Camera) -> None:
    """Gumbel, the mascot, in each of its movements, as it stands still for those who ask for less motion."""
    camera.go("project/ai", height=340)
    camera.page.set_viewport_size({"width": 1000, "height": 340})
    camera.page.emulate_media(reduced_motion="reduce")
    camera.page.evaluate(GUMBELS, [list(MOVES.items()), GRID])
    camera.shoot("_static/chat-gumbel")
    camera.page.emulate_media(reduced_motion=None)


def settings(camera: Camera, project: Path) -> None:
    """The pages of the Project tab, each with a change."""
    page = camera.page
    households = pl.read_csv(project / "inputs/households.csv").rename(OTHER_NAMES)
    households.write_csv(project / "inputs/my_households.csv")
    camera.go("project/data", height=800)
    type_number(page, "File of Households", "my_households.csv")
    page.get_by_role("button", name="Use the 6 that look right").click()
    page.get_by_text("6 of 7 columns matched").wait_for()
    page.evaluate("document.activeElement.blur()")
    camera.shoot("ui-project-data")
    page.get_by_role("button", name="Undo Households").click()
    camera.go("project/constants", height=800)
    type_number(page, "costPerMile", "21")
    camera.shoot("ui-project")
    camera.go("project/simulation", height=660)
    page.get_by_role("button", name="Explicit error terms").click()
    page.get_by_text("was Monte Carlo draws").wait_for()
    camera.shoot("ui-project-simulation")
    camera.go("project/keep", height=760)
    page.get_by_label("Checkpoints").select_option(label="The latest step")
    page.get_by_text("was Automatic", exact=True).wait_for()
    camera.shoot("ui-project-keep")
    camera.go("project/size", height=760)
    type_number(page, "Memory a run may use", "80%")
    page.get_by_label("Households here").first.select_option(label="A number")
    page.get_by_role("button", name="Undo Households here").wait_for()
    camera.shoot("ui-project-size")
    page.get_by_label("Households", exact=True).last.fill("1000")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Undo Households").wait_for()
    camera.go("project/files/project.yaml", height=760)
    page.get_by_role("button", name="Next change").click()
    camera.shoot("ui-project-files")
    page.get_by_role("banner").get_by_role("button", name="Open folder").hover()
    shown = {"x": 0, "y": 0, "width": 760, "height": 52}
    page.screenshot(path=camera.out / "ui-open-folder.png", clip=shown)
    page.get_by_role("button", name="Edit as text").click()
    text = page.get_by_label("The text of project.yaml")
    text.fill(text.input_value().replace("method: eet", "method: explicit"))
    page.get_by_role("button", name="Check and save").click()
    page.locator(".pbad").wait_for()
    camera.shoot("ui-project-files-refused")
    page.get_by_role("button", name="Cancel").click()
    page.get_by_role("button", name="Show changes").click()
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()


def formulas(camera: Camera) -> None:
    """A formula that is written, and what is picked among the nests."""
    page = camera.page
    camera.go("activitysim.auto_ownership")
    page.locator('[data-term="3"] .pill').first.click()
    page.keyboard.type("p.")
    page.locator("[role=option]").first.wait_for()
    camera.shoot("ui-formula")
    camera.go("activitysim.tour_mode_choice", height=850)
    page.get_by_role("button", name=re.compile("^Nests")).click()
    for nest in ("SHAREDRIDE2", "SHAREDRIDE3"):
        page.locator(f'[data-nest="{nest}"] .nn').click()
    page.get_by_label("New nest").fill("SHARED")
    camera.shoot("ui-nests-edit")


def many_numbers(camera: Camera) -> None:
    """Numbers that are chosen together, and what they would become."""
    page = camera.page
    camera.go("activitysim.auto_ownership")
    page.get_by_role("textbox", name="2 drivers, 2 cars").click()
    page.get_by_role("textbox", name="4 or more drivers, 4+ cars").click(modifiers=["Shift"])
    page.get_by_label("Multiply by").fill("0.9")
    camera.shoot("ui-many-numbers")


def term_lines(camera: Camera) -> None:
    """A term that is open with a copy of it being written, and one that is switched off."""
    page = camera.page
    camera.go("activitysim.auto_ownership")
    page.get_by_role("button", name="2 drivers", exact=True).click()
    page.get_by_role("button", name="Switch off term 1").click()
    page.get_by_role("button", name="Switch on: 2 drivers").wait_for()
    page.get_by_role("button", name="3 drivers", exact=True).click()
    page.get_by_role("button", name="Copy term 1").click()
    page.get_by_text("Gets a coefficient of its own").wait_for()
    page.keyboard.type("5")
    page.mouse.move(0, 0)
    camera.shoot("ui-term-lines")
    page.keyboard.press("Escape")
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()


def started(project: Path, run: str, step: str, times: int) -> None:
    """Wait until a run has started a step this many times."""
    progress = project / "runs" / run / "progress.jsonl"
    until = time.monotonic() + 480
    while time.monotonic() < until:
        lines = progress.read_text(encoding="utf-8").splitlines() if progress.exists() else []
        events = [json.loads(line) for line in lines[: None if lines and lines[-1].endswith("}") else -1]]
        if sum(e["event"] == "start" and e["name"] == step for e in events) >= times:
            return
        time.sleep(0.005)
    raise SystemExit(f"runs/{run} did not start {step} {times} times in 8 minutes")


@contextmanager
def still(process: int) -> Iterator[None]:
    """A run stands still while its picture is taken."""
    os.killpg(process, signal.SIGSTOP)
    try:
        yield
    finally:
        os.killpg(process, signal.SIGCONT)


def runs(camera: Camera, project: Path) -> None:
    """The Run tab: what to run, two runs that go one after the other, when they are over, a step that is picked, a run in blocks,
    and one that fails."""
    page = camera.page
    shutil.copytree(LOOP, project, ignore=shutil.ignore_patterns("runs", ".choicegraph"))
    text = (project / "project.yaml").read_text(encoding="utf-8")
    (project / "project.yaml").write_text(text.replace("{here}/../../..", str(LOOP.parents[2])), encoding="utf-8")
    runner = camera.serve(project).runner
    saved_graph(camera, project)
    camera.go("run:", height=850)
    page.get_by_label("Most passes of loop demand_supply").wait_for()
    camera.shoot("ui-arrange")
    the_loop(camera)
    camera.go("add:", height=700)
    page.get_by_role("button", name="Add: Yes or no").click()
    page.get_by_label("Its name").fill("owns_ebike")
    page.get_by_label("What it decides").fill("Each person owns an e-bike, or not.")
    page.get_by_label("Runs after").select_option("activitysim.free_parking")
    camera.shoot("ui-add-step")
    camera.go("run", height=850)
    page.get_by_label("dearer_driving").check()
    page.get_by_role("button", name="Start 2 runs").wait_for()
    camera.shoot("ui-run-form")
    page.get_by_role("button", name="Start 2 runs").click()
    started(project, "dearer_driving", "tour_mode_choice", 1)
    with still(runner.job.proc.pid):
        page.get_by_role("heading", name="1 of 2 done").wait_for()
        camera.shoot("ui-run-asked")
    page.get_by_role("heading", name="All 2 finished").wait_for(timeout=240_000)
    camera.go("run?of=base", height=910)
    page.get_by_role("heading", name="base finished").wait_for()
    camera.shoot("ui-run-done")
    camera.go("run/activitysim.tour_mode_choice?of=base", height=910)
    page.get_by_role("region", name="Its times").wait_for()
    camera.shoot("ui-graph")
    going = command(project, "run", ".", "--name", "blocks", "--blocks", "4", "--workers", "2")
    started(project, "blocks", "non_mandatory_tour_frequency", 7)  # by the third block, in the second pass
    with still(going.pid):
        camera.go("run", height=850)
        page.locator("[data-run=now]").first.wait_for()
        camera.shoot("ui-run")
    going.wait()
    spec = project / "packages/activitysim/models" / SPEC.name
    spec.parent.mkdir(parents=True)
    few = SPEC.read_text(encoding="utf-8").replace("dest.HEREMPN > 0", "dest.HEREMPN > 50000")  # no zone has as many
    spec.write_text(few, encoding="utf-8")
    shutil.copy(SPEC.with_suffix(".csv"), spec.parent)
    command(project, "run", ".", "--name", "few_shops").wait()
    camera.go("run?of=few_shops", height=850)
    page.get_by_role("heading", name="few_shops failed").wait_for()
    camera.shoot("ui-run-failed")


def only_what_changed(camera: Camera, project: Path) -> None:
    """The Run tab after an edit: which steps run again, and which are taken from the saved run."""
    page = camera.page
    command(project, "run", ".", "--checkpoint", "all").wait()
    camera.serve(project)
    camera.go("activitysim.stop_frequency")
    type_number(page, "Walking to all stops", "-2.5")
    page.get_by_text("15 numbers changed").wait_for()
    camera.go("run", height=850)
    page.get_by_role("radio", name=re.compile("^Only what changed")).check()
    page.get_by_role("button", name=re.compile(r"^Run \d+ steps again")).wait_for()
    camera.shoot("ui-run-only-changed")
    camera.go("activitysim.stop_frequency")
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()


SECOND_CAR = "description: a second car costs more to own\ncoefficients: {car_ownership: {'coef_asc[2]': -1.6}}\n"


def few_need(camera: Camera, project: Path, data: Path) -> None:
    """The fold of the Run form with what few runs need, on the example that runs on segments."""
    page = camera.page
    shutil.copytree(SEGMENTS, project, ignore=shutil.ignore_patterns("runs", "inputs", ".choicegraph"))
    shutil.copytree(data, project / "inputs", ignore=shutil.ignore_patterns("cache", "*.zarr", "skims"))
    (project / "scenarios").mkdir()
    (project / "scenarios/dearer_second_car.yaml").write_text(SECOND_CAR, encoding="utf-8")
    text = (project / "project.yaml").read_text(encoding="utf-8").replace("file: households\n", "file: '{people}'\n")
    (project / "project.yaml").write_text(f"{text}options:\n  people: households\n", encoding="utf-8")
    for name in ("base", "last_week"):
        command(project, "run", ".", "--mode", "fractional", "--name", name).wait()
    camera.serve(project)
    camera.go("run", height=850)
    page.get_by_role("button", name="More settings").click()
    page.get_by_role("checkbox", name="The project as it is").uncheck()
    page.get_by_role("checkbox", name="dearer_second_car").check()
    page.get_by_label("Scenarios start from").select_option("last_week")
    page.get_by_label("Result").select_option("probabilities")
    page.get_by_text("--base last_week --mode fractional").wait_for()
    page.get_by_role("button", name="Start the run").scroll_into_view_if_needed()
    camera.shoot("ui-run-rare")


def revert_all(page: Page) -> None:
    page.get_by_role("button", name="Revert all…").click()
    page.get_by_role("button", name=re.compile(r"^Revert (it|all \d+)$")).click()


def the_loop(camera: Camera) -> None:
    """The page of a loop beside the run order, with a limit that was changed."""
    page = camera.page
    camera.go("loop:demand_supply", height=560)
    type_number(page, "Most passes of loop demand_supply", "6")
    page.evaluate("document.activeElement.blur()")
    page.get_by_text("under 1%").first.wait_for()
    page.wait_for_timeout(700)
    page.screenshot(path=camera.out / "ui-loop.png", clip={"x": 0, "y": 52, "width": 1000, "height": 440})
    print("ui-loop")
    page.get_by_role("button", name="Show changes").click()
    page.get_by_role("button", name=re.compile("^Undo .*passes")).click()  # not what the example itself changes
    page.get_by_role("button", name="Close").click()
    page.get_by_text("at most 10 passes").first.wait_for()


def saved_graph(camera: Camera, project: Path) -> None:
    """The page that `choicegraph graph -o` writes, with a table picked."""
    page, file = camera.page, project.parent / "graph.html"
    command(project, "graph", ".", "-o", str(file)).wait()
    page.set_viewport_size({"width": 1360, "height": 800})
    page.goto(file.as_uri())
    page.get_by_role("button", name="households", exact=True).first.click()
    page.get_by_role("heading", name="households").wait_for()
    camera.shoot("ui-graph-table")


def saved_tables(camera: Camera, project: Path) -> None:
    """The page that Save as a page makes of the tables, with a word in its search box."""
    page, file = camera.page, project.parent / "tables.html"
    command(project, "tables", ".", "-o", str(file)).wait()
    page.set_viewport_size({"width": 1360, "height": 850})
    page.goto(file.as_uri())
    page.get_by_role("searchbox").fill("income")
    camera.shoot("ui-saved-tables")


def on_a_phone(camera: Camera, project: Path) -> None:
    """A model, its steps and a run; a term from the first letters of a name to its row in the table; and the keys of its numbers."""
    page = camera.page
    camera.serve(project)
    screens = []
    camera.go("activitysim.auto_ownership", height=780)
    screens.append(camera.screen())
    page.get_by_role("button", name=re.compile("^Steps")).click()
    screens.append(camera.screen())
    camera.go("results?base=base", height=780)
    page.get_by_role("heading", name="Who and what to count").wait_for()
    screens.append(camera.screen())
    camera.side_by_side("_static/ui-phone", screens)
    screens = []
    camera.go("activitysim.auto_ownership", height=560)
    page.get_by_role("button", name="Add a term").click()
    page.keyboard.type("wor")
    page.locator("[role=option]").first.wait_for()
    screens.append(camera.screen())
    page.locator("[role=option]").first.click()
    page.get_by_role("option", name="is 1 or more").wait_for()
    screens.append(camera.screen())
    page.get_by_role("option", name="is 1 or more").click()
    page.get_by_label("Name of the term").fill("Somebody works")
    page.get_by_role("button", name="Add", exact=True).click()
    page.locator(".npad").wait_for()  # the keys for its number
    screens.append(camera.screen())
    camera.side_by_side("_static/ui-formula-phone", screens)
    screens = []
    camera.go("activitysim.auto_ownership", height=600)
    page.get_by_role("textbox", name="4 or more drivers, 2 cars").tap()
    screens.append(camera.screen())
    page.locator(".row > .rn").nth(2).tap()
    for key in ("Multiply by", "0", "Point", "9"):
        page.locator(".npad").get_by_role("button", name=key, exact=True).tap()
    screens.append(camera.screen())
    page.get_by_role("button", name="All 4").tap()
    page.locator(".npad").get_by_role("button", name="Undo").wait_for()
    screens.append(camera.screen())
    camera.side_by_side("_static/ui-many-numbers-phone", screens)
    page.goto("about:blank")


def first_page(camera: Camera, home: Path) -> None:
    """The first page: the projects of this computer, and what an import says once it is done."""
    page = camera.page
    given = {name: os.environ.get(name) for name in ("HOME", "XDG_CONFIG_HOME")}
    os.environ |= {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "settings")}  # the page writes folders from ~
    try:
        shutil.copytree(CONFIGS, home / "asim" / "configs")
        app = App(home, 0, token="t0ken")
        for name, days in (("bay_area", 16), ("brisbane", 1), ("my_city", 0)):
            command(home / "asim", "new", str(home / "models" / name), "--extends", "mtc").wait()
            app.start.recent.add(home / "models" / name)
            held = app.start.recent.all()
            app.start.recent.file.write_text(json.dumps([{**held[0], "when": time.time() - days * 86400}, *held[1:]]))
        threading.Thread(target=app.serve_forever, daemon=True).start()
        page.set_viewport_size({"width": 1360, "height": 1035})  # tall enough for the list of examples
        page.goto(app.url)
        page.get_by_role("radio", name=re.compile("^Brisbane")).first.check()
        page.get_by_role("form", name="From a starter").get_by_label("Name").fill("my_brisbane")
        asim = page.get_by_role("form", name="From ActivitySim")
        asim.get_by_label("Configs folder", exact=True).fill("~/asim/configs")
        asim.get_by_label("Name").fill("our_region")
        camera.shoot("ui-start")
        asim.get_by_role("button", name="Import it").click()
        made = page.get_by_role("region", name="our_region is made")
        made.wait_for()
        page.wait_for_timeout(700)
        made.screenshot(path=camera.out / "ui-start-import.png")
        app.shutdown()
    finally:
        for name, value in given.items():
            os.environ.pop(name) if value is None else os.environ.update({name: value})


def against_activitysim(camera: Camera, folder: Path) -> None:
    """The import of prototype_mtc against ActivitySim's run on the test data, with two digits of one coefficient swapped."""
    page, project = camera.page, folder / "our_region"
    folder.mkdir()
    shutil.copytree(SLICE / "activitysim_run", folder / "activitysim_output")
    command(folder, "import", "activitysim", str(CONFIGS), str(project)).wait()
    (project / "inputs").mkdir()
    for file in ("land_use.csv", "households.csv", "persons.csv", "skims.omx"):
        shutil.copy(SLICE / file, project / "inputs" / file)
    cars = project / "packages/activitysim/models/auto_ownership.csv"
    cars.write_text(cars.read_text(encoding="utf-8").replace("1.1865", "1.8165"), encoding="utf-8")
    camera.serve(project)
    camera.go("against", height=760)
    page.get_by_role("textbox", name="Output folder").fill("../activitysim_output")
    page.get_by_role("button", name="Check", exact=True).click()
    page.get_by_role("button", name="Check again").wait_for(timeout=120_000)
    camera.shoot("ui-against")
    page.get_by_role("button", name="auto_ownership_simulate").first.click()
    page.get_by_role("button", name="See why the first ones differ").click()
    why = page.get_by_role("group").first
    why.wait_for(timeout=120_000)
    page.wait_for_timeout(500)
    why.screenshot(path=camera.out / "ui-against-model.png")


FASTER = """description: trains and buses 20% quicker
skims:
  times:
    '*_TOTIVT': 0.8
"""
DEARER_TOO = """description: and driving costs 25 cents a mile
extends: faster_transit
constants:
  costPerMile: 25
"""
PATIENT = """description: and people can work on the train, so that a minute on it weighs less
extends: faster_transit
coefficients:
  tour_mode_choice:
    coef_ivt[work]: -0.01
"""


def scenarios(camera: Camera, project: Path) -> None:
    """The Scenarios tab: the tree of four, one of which was just changed, what a new row can be of, and each number of a coefficient."""
    page = camera.page
    shutil.copytree(LOOP, project, ignore=shutil.ignore_patterns("runs", "studies", ".choicegraph"))
    for name, text in {"faster_transit": FASTER, "faster_and_dearer": DEARER_TOO, "work_on_the_train": PATIENT}.items():
        (project / f"scenarios/{name}.yaml").write_text(text, encoding="utf-8")
    camera.serve(project)
    camera.go("scenarios", height=670)
    type_number(page, "*_TOTIVT in faster_transit", "0.75")
    page.get_by_text("faster_and_dearer and work_on_the_train follow.").wait_for()
    page.get_by_role("heading", name="Scenarios").click()
    page.wait_for_timeout(1700)  # the band that changed is no longer lit
    camera.shoot("ui-scenarios")
    page.get_by_role("button", name="Change something else").click()
    page.get_by_role("button", name="A coefficient").click()
    page.get_by_label("The model").select_option("tour_mode_choice")
    page.get_by_label("Find", exact=True).fill("auto_")
    page.set_viewport_size({"width": 1360, "height": 860})
    page.mouse.move(0, 0)
    camera.shoot("ui-scenarios-add")
    page.get_by_role("button", name=re.compile("^ASC_auto_deficient")).click()
    page.get_by_role("button", name="Show the 192 numbers").click()
    table = page.get_by_role("region", name="The numbers of ASC_auto_deficient")
    table.get_by_role("button", name="work_on_the_train").click()
    type_number(page, "ASC_auto_deficient for Work, Walk in work_on_the_train", "2.6")
    type_number(page, "ASC_auto_deficient for School, Bike in work_on_the_train", "0.4")
    table.get_by_role("button", name="School", exact=True).click()
    table.get_by_label("A value for all of them").fill("×0.9")
    page.set_viewport_size({"width": 1360, "height": 1800})  # all of the table
    page.wait_for_timeout(1700)
    table.screenshot(path=camera.out / "ui-scenarios-table.png")
    page.get_by_role("button", name="Close the 192 numbers").click()
    page.get_by_role("button", name="Show the 10 numbers").click()
    type_number(page, "coef_ivt for School in work_on_the_train", "-0.018")
    page.get_by_role("heading", name="Scenarios").click()
    page.set_viewport_size({"width": 1360, "height": 1000})
    page.wait_for_timeout(1700)
    page.locator(".num-of").evaluate("e => window.scrollBy(0, e.getBoundingClientRect().top - 330)")
    camera.shoot("ui-scenarios-numbers")


DEARER = "description: driving costs 25 cents a mile\nconstants:\n  costPerMile: 25\n"


def study(camera: Camera, project: Path) -> None:
    """A study from its first range to its results: in the sheet, on the Run tab before and while it goes, and read."""
    page = camera.page
    for name, text in {"dearer_driving": DEARER, "faster_transit": FASTER}.items():
        (project / f"scenarios/{name}.yaml").parent.mkdir(exist_ok=True)
        (project / f"scenarios/{name}.yaml").write_text(text, encoding="utf-8")
    of_all = (project / "project.yaml").read_text(encoding="utf-8").replace("sample: 200\n", "")
    (project / "project.yaml").write_text(of_all, encoding="utf-8")
    camera.serve(project)
    camera.go("scenarios", height=740)
    page.get_by_role("button", name="New uncertainty study").click()
    page.get_by_label("Name of the study").fill("fuel_and_time")
    page.get_by_role("button", name="Make it").click()
    type_number(page, "costPerMile in fuel_and_time", "-20% to +50% called fuel")
    page.get_by_text("called fuel").wait_for()
    type_number(page, "*_TOTIVT in fuel_and_time", "sd 10%")
    page.get_by_label("What fuel_and_time is", exact=True).fill("how sure are we of transit demand?")
    page.keyboard.press("Enter")
    type_number(page, "Runs of fuel_and_time", "20")
    page.get_by_role("button", name="What fuel_and_time runs").click()
    page.get_by_label("Add to Scenarios", exact=True).select_option("dearer_driving")
    page.get_by_role("button", name="Take out dearer_driving").wait_for()
    page.get_by_role("heading", name="Scenarios", exact=True).click()
    camera.shoot("ui-study-sheet")
    page.get_by_role("button", name="Run fuel_and_time").click()
    page.get_by_role("button", name="Start 43 runs").wait_for()
    camera.shoot("ui-study-form")
    page.get_by_role("button", name="Start 43 runs").click()
    page.locator(".rs-count", has_text=re.compile(r"^2\d of 43")).wait_for(timeout=300_000)
    page.locator("[data-run=now]").first.wait_for(timeout=60_000)
    camera.shoot("ui-study-going")
    page.get_by_role("heading", name="fuel_and_time finished").wait_for(timeout=300_000)
    page.locator(".r-home").get_by_role("button", name="See the results").click()
    page.get_by_text("What is uncertain").wait_for()
    page.set_viewport_size({"width": 1360, "height": 960})
    camera.shoot("ui-study-results")


def main(data: Path, out: Path, chromium: str | None = None) -> None:
    folder = Path(tempfile.mkdtemp())
    open_folder._why_not = lambda: ""  # as on a computer with a desktop
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_context(device_scale_factor=2).new_page()
        page.set_default_timeout(20_000)
        camera = Camera(page, out)

        (folder / "you").mkdir()
        first_page(camera, folder / "you")
        against_activitysim(camera, folder / "import")
        project = new(folder, "my_region", data)
        kept = (project / "inputs").rename(folder / "kept")
        camera.serve(project)
        camera.go("run", height=700)
        page.get_by_role("button", name="Get it").wait_for()
        camera.shoot("ui-to-get")
        kept.rename(project / "inputs")
        models(camera)
        formulas(camera)
        many_numbers(camera)
        term_lines(camera)
        edits(camera)
        settings(camera, project)
        assistant(camera, project)
        gumbel(camera)
        saved_tables(camera, project)
        disk_space(camera, data, folder / "disk")
        who_changed_what(camera, data, folder / "log")
        only_what_changed(camera, project)
        few_need(camera, folder / "segments", data)
        phone = browser.new_context(device_scale_factor=2, has_touch=True, is_mobile=True).new_page()
        on_a_phone(Camera(phone, out, width=402), project)
        scenarios(camera, folder / "bay_area")
        runs(camera, folder / "loop")
        study(camera, project)
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:4])
