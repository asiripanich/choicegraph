"""Take the pictures of docs/ai-chat.md: the chart that a chat shows (docs/_static/chat-chart.png), and the app that it opens on the same run
(docs/_static/chat-open-app.png); and of docs/ai-chat-guide.md: what the chat points at there (docs/_static/chat-points.png and chat-rows.png); and of
docs/ai-chat-edit.md: an edit that waits for the person (docs/_static/chat-edit.png).

    uv run --extra mcp --group browser python docs/capture_chat.py PROJECT OUT_DIR DATA [CHROMIUM]

PROJECT is the project of docs/quickstart.md, with its run `base` (docs/capture_households.py makes one: WORK/quickstart/myregion), and CHROMIUM
a browser to use instead of Playwright's own. What the AI would ask for is asked for here: a scenario in which transit costs half as much is written and
run, unless the project has it. The words of the page's example come from the same run.

The charts of who gains and of the effect of each change (docs/_static/chat-gains.png and chat-parts.png) need trips as long as a region's, or dearer
driving costs next to nothing. They are of a project made beside PROJECT, PROJECT-gains: the MTC starter on 50,000 households of the whole
region, with explicit error terms and no shadow prices (docs/who-gains.md). DATA holds `region-50k/` and `skims/`, as
`scripts/data_pack.sh use DATA region-50k skims` copies them.
"""

import shutil
import sys
import time
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from capture_ui import Camera
from playwright.sync_api import sync_playwright

from choicegraph.chat.answers import Chat

HALF = "half_fares"
LOW = "income_in_thousands < 30"
SAYS = "Transit costs half of what it does today; nothing else changes"
BOTH = "cheaper_transit"  # half fares, and driving a tenth dearer
TWO = [{"id": "skims/*_FAR", "value": "-50%"}, {"id": "constants/costPerMile", "value": "+10%"}]
NAMED = 'parts:\n  half fares: "*_FAR"\n  dearer driving: costPerMile\n'
REGION = """\
name: bay_area
extends: activitysim/mtc
method: eet
steps:
  activitysim.school_location: {shadow_pricing: null}
  activitysim.workplace_location: {shadow_pricing: null}
"""
POINTS = "([what, note]) => import('/static/chat-pointer.js').then((its) => its.pointAt(what, note))"
PROPOSES = "(its) => import('/static/common.js').then((c) => c.api('propose', its))"
FRAME = '<!doctype html><body style="margin: 0"><iframe style="width: 100%; border: 0"></iframe>'
# what an AI assistant does for a chart: it shows the page in a frame, answers its first message, and gives it the result
PROGRAM = """([page, result]) => new Promise((yes) => {
  const frame = document.querySelector('iframe'), to = (message) => frame.contentWindow.postMessage({jsonrpc: '2.0', ...message}, '*');
  addEventListener('message', ({data: said}) => {
    if (said.method === 'ui/initialize') to({id: said.id, result: {hostCapabilities: {serverTools: {}}, hostContext: {theme: 'light', styles: {variables: {}}, availableDisplayModes: ['inline', 'fullscreen']}}});
    if (said.method === 'ui/notifications/initialized') { to({method: 'ui/notifications/tool-result', params: {structuredContent: result}}); setTimeout(yes, 700); }
    if (said.method === 'ui/notifications/size-changed') frame.style.height = `${said.params.height}px`;
  });
  frame.srcdoc = page;
})"""


def finish(chat: Chat, scenario: str = "") -> None:
    """Run a scenario, or the project as it is, to its end."""
    name = scenario or "base"
    if (chat.workspace.root / "runs" / name / "run.json").exists():
        return
    print(chat.run_scenario(scenario))
    while chat._goes(name):
        time.sleep(1)
    print(chat.run_status(name))


def told_apart(project: Path, data: Path) -> dict[str, dict]:
    """The charts of who gains and of the effect of each change, by the name of their picture."""
    region = project.with_name(f"{project.name}-gains")
    if not region.exists():
        (region / "inputs").mkdir(parents=True)
        for table in ("households", "persons", "land_use"):
            shutil.copy(data / "region-50k" / f"{table}.parquet", region / "inputs")
        (region / "project.yaml").write_text(REGION, encoding="utf-8")
        (region / "local.yaml").write_text(f"skims_dir: {data}\n", encoding="utf-8")
    chat = Chat(region, wait=1800)
    finish(chat)
    scenario = region / "scenarios" / f"{BOTH}.yaml"
    if not scenario.exists():
        print(chat.write_scenario(BOTH, "Half the transit fares, and driving 10% dearer a mile", TWO))
        scenario.write_text(scenario.read_text(encoding="utf-8") + NAMED, encoding="utf-8")
    finish(chat, BOTH)
    charts = {}
    for name, told in (("chat-gains", chat.who_gains(BOTH)), ("chat-parts", chat.what_did_what(BOTH))):
        assert not isinstance(told, str), told
        print(told.text)
        charts[name] = told.chart
    return charts


def edit(camera: Camera) -> None:
    """What a chat proposes for a utility. Nothing is saved, so the project stays as it is."""
    step = "activitysim.tour_mode_choice"
    first = {"do": "change", "term": 1, "label": "Aged 16 to 21", "why": "Let the young driver term run to age 21"}
    second = {"do": "add", "formula": "p.coef_age65_walk[alt] * (chooser.age >= 65)", "start": "WALK=-0.5"}
    second |= {"label": "Aged 65 or over", "why": "Make walking less likely from age 65"}
    camera.go(step, height=780)
    camera.page.locator(".sheet .row").first.wait_for()
    first["formula"] = "p.coef_age1619_da_multiplier[purpose, alt] * (chooser.age >= 16 and chooser.age <= 21)"
    for its in (first, second):
        said = camera.page.evaluate(PROPOSES, {"step": step, "assistant": "claude-ai", **its})
        assert "refused" not in said, said
    camera.page.get_by_text("proposes 2 changes").wait_for()
    camera.shoot("_static/chat-edit")


def main(project: Path, out: Path, data: Path, chromium: str | None = None) -> None:
    chat = Chat(project)
    if not (project / "runs" / HALF).exists():
        print(chat.write_scenario(HALF, SAYS, [{"id": "skims/*_FAR", "value": "-50%"}]))
        print(chat.run_scenario(HALF))
        while not (project / "runs" / HALF / "run.json").exists():
            time.sleep(1)
            print(chat.run_status(HALF))
    told = chat.results(HALF)
    print(told.text)
    charts = told_apart(project, data)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        chart = (files("choicegraph.chat") / "chart.html").read_text(encoding="utf-8")
        for name, result in {"chat-chart": told.chart, **charts}.items():
            page = browser.new_page(viewport={"width": 760, "height": 900}, device_scale_factor=2)
            page.set_content(FRAME)
            page.evaluate(PROGRAM, [chart, result])
            page.locator("iframe").screenshot(path=out / f"_static/{name}.png")
            page.close()
        camera = Camera(browser.new_page(device_scale_factor=2), out, width=1200)
        camera.serve(project)
        camera.go(f"results?base=base&runs={HALF}", height=660)
        camera.page.locator(".cresult:not(.cdim)").first.wait_for()
        camera.page.wait_for_timeout(1500)  # numbers and boxes fade in
        camera.shoot("_static/chat-open-app")
        camera.go("scenarios", height=400)
        camera.page.get_by_role("button", name="New scenario").wait_for()
        camera.page.evaluate(POINTS, [f"*_FAR in {HALF}", "All fares times this number"])
        camera.shoot("_static/chat-points")
        (project / "segments.yaml").write_text(f"low_income: {{households: {LOW}}}\n", encoding="utf-8")
        camera.go(f"results?base=base&runs={HALF}&open=tour_mode_choice&f.households={quote(LOW)}", height=760)
        camera.page.locator(".cresult:not(.cdim) .crow.data").first.wait_for()
        camera.page.wait_for_timeout(1500)
        camera.page.evaluate(POINTS, ["Walk to bus; Walk to heavy rail; Walk", "Bus and rail gain what walking loses"])
        camera.shoot("_static/chat-rows")
        edit(camera)
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
