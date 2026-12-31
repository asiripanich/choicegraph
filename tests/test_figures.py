"""The public performance figures (docs/_figures.yaml): the pages show what the file says, the file holds every figure of the
pages that it covers, and none of choicegraph's is of an older release unless kept on purpose. The roadmap and the README's
video name the release in pyproject.toml. So the pull request of a release fails until they are all brought up to date."""

import importlib.util
import re
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
FIGURES = yaml.safe_load((ROOT / "docs" / "_figures.yaml").read_text(encoding="utf-8"))
RUNS = FIGURES["runs"]
# the release that is out, or being made: 0.6.1 goes out with the figures of 0.6
RELEASE = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"].rsplit(".", 1)[0]
AMOUNT = re.compile(r"(?<![\w.,])\d[\d,]*(?:\.\d+)? ?(?:s|seconds|min|minutes|h|hours|GB|TB)\b")


def read(page: str) -> str:
    return (ROOT / page).read_text(encoding="utf-8")


def forms(value) -> list[str]:
    return value if isinstance(value, list) else [value]


def pattern(form: str) -> str:
    return rf"(?<![\w.,]){re.escape(form)}(?!\w)"


def shown_on(page: str) -> list[tuple[str, dict, dict]]:
    return [(name, run, figure) for name, run in RUNS.items() for figure in run["figures"] if page in figure["pages"]]


PAGES = sorted({page for run in RUNS.values() for figure in run["figures"] for page in figure["pages"]})


@pytest.mark.parametrize("page", PAGES)
def test_a_page_shows_the_figures_of_the_file(page):
    text = read(page)
    missing = [
        f"{name}: {forms(figure['value'])[0]}"
        for name, _, figure in shown_on(page)
        if not any(re.search(pattern(form), text) for form in forms(figure["value"]))
    ]
    assert not missing, f"{page} does not show what docs/_figures.yaml says it does: change the one that is wrong"


@pytest.mark.parametrize("page", sorted(FIGURES["complete"]))
def test_every_time_and_memory_of_a_page_is_in_the_file(page):
    known = list(FIGURES["complete"][page])
    for _, run, figure in shown_on(page):
        known += forms(figure["value"]) + AMOUNT.findall(f"{run['machine']} {run.get('limit', '')}")
    text = read(page)
    for form in sorted(known, key=len, reverse=True):  # "3 h 27 min" before "27 min"
        text = re.sub(pattern(form), " ", text)
    assert AMOUNT.findall(text) == [], f"add these figures of {page} to docs/_figures.yaml"


@pytest.mark.parametrize("name", RUNS)
def test_a_run_says_what_it_was_measured_on(name):
    run = RUNS[name]
    assert run["by"] in ("choicegraph", "ActivitySim")
    assert all(run.get(key) for key in ("version", "date", "machine", "source", "figures"))
    assert run.get("draws") in (None, "monte_carlo", "eet")


def old(run: dict, release: str) -> bool:
    """Older than the release. Figures of a release in development are right until that release, which measures again."""
    if run["by"] != "choicegraph" or run.get("kept", {}).get("at") == release:
        return False
    of, now = ([int(part) for part in version.split(".")] for version in (run["version"], release))
    return of <= now if run.get("development") else of < now


def test_no_figure_is_of_an_older_release():
    stale = {name: run["version"] for name, run in RUNS.items() if old(run, RELEASE)}
    assert not stale, (
        f'these figures are older than {RELEASE}: measure them again, or keep them with `kept: {{at: "{RELEASE}", why: ...}}`'
    )


def test_a_figure_kept_for_one_release_is_asked_about_at_the_next():
    run = {"by": "choicegraph", "version": "0.3", "kept": {"at": "0.6"}}
    assert not old(run, "0.6") and old(run, "0.7")
    assert not old({"by": "ActivitySim", "version": "1.3"}, "0.7")
    coming = {"by": "choicegraph", "version": "0.7", "development": True}
    assert not old(coming, "0.6") and old(coming, "0.7")


def test_the_roadmap_says_that_the_release_is_out():
    row = re.search(rf"^\| \[{re.escape(RELEASE)}\]\([^)]*\)(.*?)\|", read("docs/roadmap.md"), flags=re.M)
    assert row and row[1].strip() == ", out", f'docs/roadmap.md: mark {RELEASE} ", out"'
    # in the figure, a release's box goes from its title to the next one
    box = read("docs/_static/roadmap.svg").partition(f">{RELEASE}</text>")[2].partition('class="cg-title"')[0]
    assert "✓ Out" in box, f"docs/_static/roadmap.svg: mark {RELEASE} as out"


def test_the_video_of_the_readme_is_of_the_release():
    spec = importlib.util.spec_from_file_location("figures_videos", ROOT / "docs" / "_videos.py")
    videos = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = videos  # its dataclass looks itself up there
    spec.loader.exec_module(videos)
    video = next(v for v in videos.VIDEOS if v.name == FIGURES["readme_video"]["name"])
    assert f"_static/video/{video.name}.jpg" in read("README.md")
    kept = FIGURES["readme_video"].get("kept", {}).get("at") == RELEASE
    assert kept or f"choicegraph {RELEASE}" in video.recorded, (
        f"the README's video is older than {RELEASE}: make it again"
    )


def test_one_measure_has_one_value():
    """A figure that is labelled with its measure (the same run, machine and settings) has one value in the whole file.

    The same benchmark must not show two values on any page, so a second value for a label is refused here, wherever it is.
    """
    seen = {}
    for name, run in RUNS.items():
        for figure in run.get("figures", []):
            label = figure.get("measure")
            if not label:
                continue
            value = figure["value"]
            first = value[0] if isinstance(value, list) else value
            number = float(re.match(r"[\d,.]+", str(first)).group().replace(",", ""))
            seen.setdefault(label, {})[name] = number
    conflicts = {label: values for label, values in seen.items() if len(set(values.values())) > 1}
    assert not conflicts, f"one measure has two values, keep one: {conflicts}"
