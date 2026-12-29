"""Take the pictures of docs/ai-chat.md: the chart that a chat shows (docs/_static/chat-chart.png), and the app that it opens on the same run
(docs/_static/chat-open-app.png).

    uv run --extra mcp --group browser python docs/capture_chat.py PROJECT OUT_DIR [CHROMIUM]

PROJECT is the project of docs/quickstart.md, with its run `base` (docs/capture_households.py makes one: WORK/quickstart/myregion), and CHROMIUM
a browser to use instead of Playwright's own. What the AI would ask for is asked for here: a scenario in which transit costs half as much is written and
run, unless the project has it. The words of the page's example come from the same run.
"""

import sys
import time
from importlib.resources import files
from pathlib import Path

from capture_ui import Camera
from playwright.sync_api import sync_playwright

from choicegraph.chat.chat import Chat

HALF = "half_fares"
SAYS = "Transit costs half of what it does today; nothing else changes"
FRAME = '<!doctype html><body style="margin: 0"><iframe style="width: 100%; border: 0"></iframe>'
# what an AI program does for a chart: it shows the page in a frame, answers its first message, and gives it the result
PROGRAM = """([page, result]) => new Promise((yes) => {
  const frame = document.querySelector('iframe'), to = (message) => frame.contentWindow.postMessage({jsonrpc: '2.0', ...message}, '*');
  addEventListener('message', ({data: said}) => {
    if (said.method === 'ui/initialize') to({id: said.id, result: {hostCapabilities: {serverTools: {}}, hostContext: {theme: 'light', styles: {variables: {}}, availableDisplayModes: ['inline', 'fullscreen']}}});
    if (said.method === 'ui/notifications/initialized') { to({method: 'ui/notifications/tool-result', params: {structuredContent: result}}); setTimeout(yes, 700); }
    if (said.method === 'ui/notifications/size-changed') frame.style.height = `${said.params.height}px`;
  });
  frame.srcdoc = page;
})"""


def main(project: Path, out: Path, chromium: str | None = None) -> None:
    chat = Chat(project)
    if not (project / "runs" / HALF).exists():
        print(chat.write_scenario(HALF, SAYS, [{"id": "skims/*_FAR", "value": "-50%"}]))
        print(chat.run_scenario(HALF))
        while not (project / "runs" / HALF / "run.json").exists():
            time.sleep(1)
            print(chat.run_status(HALF))
    told = chat.results(HALF)
    print(told.text)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 760, "height": 900}, device_scale_factor=2)
        page.set_content(FRAME)
        page.evaluate(PROGRAM, [(files("choicegraph.chat") / "chart.html").read_text(encoding="utf-8"), told.chart])
        page.locator("iframe").screenshot(path=out / "_static/chat-chart.png")
        camera = Camera(browser.new_page(device_scale_factor=2), out, width=1200)
        camera.serve(project)
        camera.go(f"results?base=base&runs={HALF}", height=660)
        camera.page.locator(".cresult:not(.cdim)").first.wait_for()
        camera.page.wait_for_timeout(1500)  # numbers and boxes fade in
        camera.shoot("_static/chat-open-app")
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), *sys.argv[3:4])
