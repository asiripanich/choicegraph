"""The release benchmark (benchmarks/release/): what it writes to docs/_benchmark.json reaches the pages as it is, so that
nobody types a figure."""

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


figures = _load("release_figures", ROOT / "benchmarks" / "release" / "figures.py")
release = _load("release_run", ROOT / "benchmarks" / "release" / "run.py")


def _region(seconds: float, own: float, total: float, count: int, limit: int = 20) -> dict:
    runs = [{"seconds": seconds + 3 * i, "own_gb": own, "skims_gb": 3.2, "total_gb": total} for i in range(count)]
    return {"households": 1, "memory_limit_gb": limit, **runs[count // 2], "runs": runs}


def _result() -> dict:
    regions = {"bay_area": _region(290.0, 11.0, 14.0, 3), "san_diego": _region(5900.0, 16.0, 36.2, 1, 32)}
    found = {
        "date": "2027-01-20",
        "machine": "A laptop, 11 cores, 36 GB, macOS",
        "flags": "--workers 8",
        "regions": regions,
    }
    return {"version": "0.7.0", "commit": "a", "code": "b", "laptop": found}


def test_a_figure_is_written_the_way_it_was():
    found = _region(12430.0, 6.04, 14.3, 3)
    assert figures.say("3 h 27 min", found, "seconds") == "3 h 27 min"
    assert figures.say("207 min", found, "seconds") == "207 min"
    assert figures.say("5.1 minutes", {"seconds": 297.0}, "seconds") == "5.0 minutes"
    assert figures.say("3 GB", found, "skims_gb") == "3 GB" and figures.say("3.0 GB", found, "skims_gb") == "3.2 GB"
    assert figures.say("304 to 310 s", found, "seconds", spread=True) == "12430 to 12436 s"


def test_the_pages_get_the_new_figures(tmp_path):
    pages = {p for run in figures.runs_of(ROOT).values() for figure in run["figures"] for p in figure["pages"]}
    for page in [*pages, "docs/_figures.yaml"]:
        (tmp_path / page).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / page, tmp_path / page)
    notes = figures.apply(_result(), tmp_path)
    runs = yaml.safe_load((tmp_path / "docs" / "_figures.yaml").read_text(encoding="utf-8"))["runs"]
    assert runs["release-bay-area"]["release"] == "0.7.0" and "kept" not in runs["release-bay-area"]
    assert runs["release-four-cores"] == figures.runs_of(ROOT)["release-four-cores"]  # not measured this time
    written, _ = figures.ours("laptop.san_diego.seconds", tmp_path)
    assert written == ["98.3 min", "98.3 minutes"]
    readme = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "**98.3 minutes and 16.0 GB**" in readme
    assert any("README.md" in note and "still says" in note for note in notes)  # the release's name in prose
    for run in runs.values():
        for figure in run["figures"]:
            for page in (p for p in figure["pages"] if not p.endswith(".svg")):
                text = (tmp_path / page).read_text(encoding="utf-8")
                assert any(form in text for form in figures.forms(figure["value"])), (page, figure["value"])


def test_the_pages_hold_the_result_file():
    """A figure with `from:` is what the release benchmark measured, once it has written its result."""
    path = ROOT / "docs" / "_benchmark.json"
    result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for run in figures.runs_of(ROOT).values():
        for figure in run["figures"]:
            if key := figure.get("from"):
                kind, region, measure, *spread = key.split(".")
                assert kind in release.KINDS and region in release.REGIONS, key
                if found := result.get(kind, {}).get("regions", {}).get(region):
                    written = figures.forms(figure["value"])
                    assert written == [figures.say(f, found, measure, bool(spread)) for f in written], key


def test_the_charts_are_drawn_from_the_figures():
    """Nobody types a figure into a chart: what is committed is what the script draws."""
    charts = _load("release_charts", ROOT / "benchmarks" / "activitysim" / "scripts" / "benchmark_charts.py")
    drawn = (ROOT / "docs" / "_static" / "performance" / "region-vs.svg").read_text(encoding="utf-8")
    assert charts.region_vs() == drawn


def test_the_other_set_is_kept_only_beside_figures_of_the_same_code():
    before = {"version": "0.7.0", "code": "b", "four_cores": {"date": "x"}}
    assert release.merged(before, "0.7.0", "c", "b", "laptop", {})["four_cores"] == {"date": "x"}
    assert "four_cores" not in release.merged(before, "0.7.0", "c", "other", "laptop", {})


def test_figures_of_a_release_in_development_say_so(tmp_path):
    pages = {p for run in figures.runs_of(ROOT).values() for figure in run["figures"] for p in figure["pages"]}
    for page in [*pages, "docs/_figures.yaml"]:
        (tmp_path / page).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / page, tmp_path / page)
    figures.apply({**_result(), "version": "0.7.0.dev"}, tmp_path)
    run = figures.runs_of(tmp_path)["release-san-diego"]
    assert (run["version"], run["release"], run["development"], run["limit"]) == ("0.7", "0.7.0.dev", True, "32 GB")
    figures.apply(_result(), tmp_path)  # the release itself
    assert "development" not in figures.runs_of(tmp_path)["release-san-diego"]


def test_a_commit_in_development_is_not_taken_for_a_release(monkeypatch):
    code = {"v0.6.0": "tagged", "later": "changed", "tag": "tagged"}
    monkeypatch.setattr(release, "code_of", lambda commit: code[commit])

    def git(*args, check=True):
        if args[0] == "show":
            return '[project]\nversion = "0.6.0"\n'
        return "v0.6.0" if args[-1].startswith("refs/tags/") else args[-1].removesuffix("^{commit}")

    monkeypatch.setattr(release, "git", git)
    assert release.release_of("later", unreleased=True) == ("0.7.0.dev", "later")
    assert release.release_of("tag") == ("0.6.0", "tag")
    for ref, unreleased in (("later", False), ("tag", True)):
        with pytest.raises(SystemExit):
            release.release_of(ref, unreleased=unreleased)
