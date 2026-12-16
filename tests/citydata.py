"""The test city: tests/data/city, one year of travel, land use and housing on synthetic data."""

import shutil
from pathlib import Path

CITY = Path(__file__).resolve().parent / "data" / "city"
PACKAGES = ("travel", "landuse", "housing")


def copy_city(dest: Path, *packages: str) -> Path:
    """A copy of the city in dest to edit, with only these packages (default: travel) and run order."""
    keep = packages or ("travel",)
    others = [p for p in PACKAGES if p not in keep]
    shutil.copytree(CITY, dest, ignore=shutil.ignore_patterns("__pycache__", "runs", *others))
    project = dest / "project.yaml"
    text = project.read_text()
    for line in (f"packages: [{', '.join(PACKAGES)}]", f"run: [{', '.join(PACKAGES)}]"):
        assert line in text
    text = text.replace(f"packages: [{', '.join(PACKAGES)}]", f"packages: [{', '.join(keep)}]")
    project.write_text(text.replace(f"run: [{', '.join(PACKAGES)}]", f"run: [{', '.join(keep)}]"))
    return dest
