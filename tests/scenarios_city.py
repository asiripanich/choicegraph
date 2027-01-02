"""The test city with scenarios that start from one another: 2050, a toll in 2050, and trains that people like on top of that toll."""

from pathlib import Path

import choicegraph
from choicegraph.cli import main
from choicegraph.core.settings import extends, scenarios
from citydata import copy_loop

OPT = ["--option", "households=30", "-q", "--no-compile"]
FILES = {
    "2050.yaml": """description: the city in 2050
constants: {walk_limit: 2, fares: {bus: 1.5}}
coefficients: {tour_mode: {b_cost: -0.5, 'asc[low/train]': 0.4}}
options: {firms: 1500}
""",
    "toll.yaml": "extends: 2050\nconstants: {fares: {train: 2}}\ncoefficients: {tour_mode: toll.csv}\n",
    "toll.csv": "name,index,value\nb_cost,,-0.7\n",
    "rail.yaml": "extends: toll\ncoefficients: {tour_mode: {'asc[*/train]': 0.9}}\noptions: {firms: 1000}\n",
}
# what the three say together
FLAT = """constants: {walk_limit: 2, fares: {train: 2, bus: 1.5}}
coefficients: {tour_mode: {b_cost: -0.7, 'asc[*/train]': 0.9}}
options: {firms: 1000}
"""


def grown(root: Path) -> Path:
    """The project in this folder with the three scenarios."""
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("od.dist <= 3", "od.dist <= c.walk_limit"))
    (root / "constants.yaml").write_text("walk_limit: 3\nfares: {train: 1.0, bus: 0.8}\n")
    (root / "scenarios").mkdir()
    for name, text in FILES.items():
        (root / "scenarios" / name).write_text(text)
    return root


def ran(root: Path) -> Path:
    """The tree in the city whose cars slow the roads, with its runs base, 2050 and rail."""
    grown(copy_loop(root, passes=1))
    for scenario in ([], ["--scenario", "2050"], ["--scenario", "rail"]):
        assert main(["run", str(root), *scenario, *OPT]) == 0
    return root


def contents(root: Path) -> dict[str, bytes]:
    """Every file in a folder by its path, but what Results keeps of a run once it has read it, and the
    change log, which only grows."""
    its = {p.relative_to(root).as_posix(): p for p in sorted(root.rglob("*")) if p.is_file()}
    return {
        name: path.read_bytes()
        for name, path in its.items()
        if "/state/dashboard/" not in name and not name.startswith("history/")
    }


def below(root: Path) -> dict[str, str]:
    """What each scenario starts from, "" for the project."""
    chain = extends.resolve(root).chain
    return {name: next(iter(scenarios.read(chain, name).below), "") for name in scenarios.names(chain)}


def chosen(root: Path, *names: str) -> dict[str, tuple]:
    """What the project ("") and each scenario say of the constants and the options, and how many tours they give to each mode."""
    out = {}
    for name in ("", *names):
        cg = choicegraph.open(root, scenario=name or None, options={"households": 60})
        cg.run_until("tour_mode")
        tours = cg.model("tour_mode").shares()
        out[name] = cg.decl.constants.values, cg.decl.options, dict(zip(tours["alternative"], tours["weight"].round(9)))
    return out
