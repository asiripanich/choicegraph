"""Put the release benchmark's figures on the pages: docs/_benchmark.json -> docs/_figures.yaml -> the pages and charts.

    uv run python benchmarks/release/figures.py

`run.py` calls this after it has measured. A figure of docs/_figures.yaml with `from: <set>.<region>.<measure>` takes its
value from the result file (`.range` at the end: the lowest and the highest of the runs), and every page that it lists gets
the new value in place of the old one, written the same way. The charts draw what docs/_figures.yaml then holds.
"""

import datetime
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHARTS = ["benchmarks/activitysim/scripts/benchmark_charts.py", "benchmarks/region/cloud_chart.py"]


def forms(value) -> list[str]:
    return value if isinstance(value, list) else [value]


def runs_of(root: Path) -> dict:
    return yaml.safe_load((root / "docs" / "_figures.yaml").read_text(encoding="utf-8"))["runs"]


def ours(key: str, root: Path = ROOT) -> tuple[list[str], dict]:
    """The figure with `from: key`: the ways it is written, and its run."""
    for run in runs_of(root).values():
        for figure in run["figures"]:
            if figure.get("from") == key:
                return forms(figure["value"]), run
    raise KeyError(f"no figure of docs/_figures.yaml is from {key}")


def amount(form: str) -> float:
    """The number of a time or a memory: minutes for "3 h 27 min" and "5.1 min", GB for "12.0 GB"."""
    if found := re.fullmatch(r"(\d+) (?:h|hours) (\d+) (?:min|minutes)", form):
        return 60 * int(found[1]) + int(found[2])
    return float(form.split()[0])


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.1f}" if seconds < 99.95 * 60 else f"{seconds / 60:.0f}"


def say(form: str, found: dict, measure: str, spread: bool = False) -> str:
    """`form`, such as "5.1 minutes" or "11.5 to 13.0", written again with what was measured."""
    unit = form.rsplit(" ", 1)[1]
    if spread:
        values = [run[measure] for run in found["runs"]]
        low, high = min(values), max(values)
        if unit == "s":
            return f"{low:.0f} to {high:.0f} s"
        if unit in ("min", "minutes"):
            return f"{_minutes(low)} to {_minutes(high)} {unit}"
        return f"{low:.1f} to {high:.1f}" + (" GB" if unit == "GB" else "")
    value = found[measure]
    if hours := re.fullmatch(r"\d+ (h|hours) \d+ (min|minutes)", form):
        h, m = divmod(round(value / 60), 60)
        return f"{h} {hours[1]} {m} {hours[2]}"
    if unit in ("min", "minutes"):
        return f"{_minutes(value)} {unit}"
    if unit == "s":
        return f"{value:.0f} s"
    decimals = len(form.split()[0].partition(".")[2])  # "3 GB" stays round and "3.0 GB" does not
    return f"{value:.{decimals}f} {unit}"


def _day(date) -> str:
    date = date if isinstance(date, datetime.date) else datetime.date.fromisoformat(date)
    return f"{date.day} {date:%B %Y}"


def _plain(text: str) -> str:
    """A string as YAML holds it, quoted only where it must be."""
    return json.dumps(text) if re.search(r": | #|^[\[{\"'*&!|>%@`]", text) else text


def _yaml(text: str, values: dict[str, list[str]], runs: dict[str, dict]) -> str:
    """docs/_figures.yaml with the new values and what the runs say about themselves, its comments and layout kept."""
    lines, current = [], None
    for line in text.splitlines(keepends=True):
        if found := re.match(r"  ([\w-]+):\s*$", line):
            current = found[1]
        elif current in runs:
            if line.startswith(("    kept:", "    development:")):
                continue
            if (found := re.match(r"    (\w+): ", line)) and found[1] in runs[current]:
                line = f"    {found[1]}: {runs[current][found[1]]}\n"
                if found[1] == "release" and runs[current][found[1]].endswith('.dev"'):
                    line += "    development: true\n"  # said as such on the pages, and measured again for the release
            elif found := re.match(r"(      - \{from: ([\w.]+), value: )(?:\[[^\]]*\]|[^,}]+)(.*)", line, flags=re.S):
                if new := values.get(found[2]):
                    value = f"[{', '.join(new)}]" if len(new) > 1 else new[0]
                    line = found[1] + value + found[3]
        lines.append(line)
    return "".join(lines)


def apply(result: dict, root: Path = ROOT) -> list[str]:
    """Write the result's figures into docs/_figures.yaml and the pages; return what is left to a person."""
    before = runs_of(root)
    values, measured, notes = {}, {}, []
    targets = defaultdict(lambda: defaultdict(set))  # page -> how a figure is written now -> how it must be written
    for name, run in before.items():
        for figure in run["figures"]:
            old, new = forms(figure["value"]), None
            if key := figure.get("from"):
                kind, region, measure, *spread = key.split(".")
                found = result.get(kind, {}).get("regions", {}).get(region)
                if found is not None:
                    new = values[key] = [say(form, found, measure, bool(spread)) for form in old]
                    measured.setdefault(name, (kind, {}))[1][region] = len(found["runs"])
            for page in figure["pages"]:
                for a, b in zip(old, new or old):
                    targets[page][a].add(b)

    now = {}
    for name, (kind, regions) in measured.items():
        found = result[kind]
        limits = {region: found["regions"][region]["memory_limit_gb"] for region in regions}
        counted = ", ".join(
            f"{region} with --memory {limits[region]}, {count} run{'s' if count > 1 else ''}"
            for region, count in regions.items()
        )
        now[name] = {
            "version": f'"{".".join(result["version"].split(".")[:2])}"',
            "release": f'"{result["version"]}"',
            "date": found["date"],
            "limit": " and ".join(f"{gb} GB" for gb in sorted(set(limits.values()))),
            "machine": _plain(found["machine"]),
            "source": _plain(
                f"the release benchmark with {found['flags']}, every household, shadow prices on; {counted}"
            ),
        }
        for figure in before[name]["figures"]:
            if "from" not in figure:
                notes.append(f"{forms(figure['value'])[0]} of {name} does not come from the result file")

    path = root / "docs" / "_figures.yaml"
    path.write_text(_yaml(path.read_text(encoding="utf-8"), values, now), encoding="utf-8", newline="\n")

    # what a page may still say of the runs before: their release and their date
    stale = set()
    for name in measured:
        run = before[name]
        stale |= {f"choicegraph {run['version']}", _day(run["date"])}
        stale |= {run["release"]} if "release" in run else set()
    changed = {page for name in measured for figure in before[name]["figures"] for page in figure["pages"]}
    for page in sorted(changed):
        if page.endswith(".svg"):  # the charts are drawn again
            continue
        swaps = {a: next(iter(b)) for a, b in targets[page].items() if len(b) == 1 and a not in b}
        notes += [
            f"{page}: {a!r} stands for more than one figure, so change it by hand"
            for a, b in sorted(targets[page].items())
            if len(b) > 1
        ]
        text = (root / page).read_text(encoding="utf-8")
        if swaps:  # all at once, so that one new value is never taken for another's old one
            any_of = "|".join(re.escape(form) for form in sorted(swaps, key=len, reverse=True))
            text = re.sub(rf"(?<![\w.,])(?:{any_of})(?!\w)", lambda found, swaps=swaps: swaps[found[0]], text)
            (root / page).write_text(text, encoding="utf-8", newline="\n")
        notes += [
            f"{page}:{number}: still says {old!r}"
            for number, line in enumerate(text.splitlines(), 1)
            for old in sorted(stale)
            if re.search(rf"(?<![\w.]){re.escape(old)}(?!\w|\.\d)", line)
        ]
    return notes


def main() -> int:
    result = json.loads((ROOT / "docs" / "_benchmark.json").read_text(encoding="utf-8"))
    notes = apply(result)
    for script in CHARTS:
        if subprocess.run(
            [sys.executable, str(ROOT / script), str(ROOT / "docs" / "_static" / "performance")]
        ).returncode:
            return 1
    print("\nThe pages and charts have the new figures. Read each changed page as a new reader (git diff).")
    if notes:
        print("Left to you:\n" + "\n".join(f"  {note}" for note in notes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
