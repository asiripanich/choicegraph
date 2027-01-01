"""Capture what the help pages of the models show (docs/extensions/activitysim/models/) that no spec says by itself: which steps use
a model's choice in each region, and one household's choices in a saved run.

    python docs/capture_model_pages.py RUN OUT_DIR

RUN is a run of the MTC starter on ActivitySim's 25 zones and 5,000 households, without `method: monte_carlo`:

    choicegraph new mtc --from mtc
    # take the line `method:` out of mtc/project.yaml, and run the command under `fetch:` in it
    choicegraph run mtc --name base

It takes about a minute. The page maker, docs/_model_pages.py, needs only what is written here.
"""

import json
import subprocess
import sys
import warnings
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import polars as pl
import yaml
from _model_pages import REGIONS, ROOT, WORDS  # beside this file

import choicegraph as cg
from choicegraph.core.choices.share import _probabilities
from choicegraph.core.diary.everyone import holding
from choicegraph.labels import labelled

HOUSEHOLD, WORKER, TOUR = 1747499, 3891199, 3891199001
WAYS = {  # the groups of modes that a reader takes for one
    "Walk": ["WALK"],
    "Transit": ["WALK_LOC", "WALK_LRF", "WALK_EXP", "WALK_HVY", "WALK_COM", "DRIVE_LOC", "DRIVE_LRF", "DRIVE_EXP", "DRIVE_HVY", "DRIVE_COM"],
    "Bike": ["BIKE"],
    "Car": ["DRIVEALONEFREE", "DRIVEALONEPAY", "SHARED2FREE", "SHARED2PAY", "SHARED3FREE", "SHARED3PAY"],
    "Ride-hail": ["TAXI", "TNC_SINGLE", "TNC_SHARED"],
}  # fmt: skip


def used() -> dict[str, dict[str, list[str]]]:
    """model -> what uses its choice: in every region, and in some of them."""
    words = yaml.safe_load(WORDS.read_text(encoding="utf-8"))

    def readers(model: str, folder: str) -> set[str]:
        said = words["models"][model]
        command = [sys.executable, "-m", "choicegraph", "trace", said["column"], str(ROOT / folder), "--json"]
        read = json.loads(subprocess.run(command, check=True, capture_output=True, encoding="utf-8").stdout)["read"]
        steps = {each["step"].split(".")[1] for each in read} - {model}
        return {name for name, its in words["steps"].items() if steps & set(its)}

    out = {}
    with ThreadPoolExecutor(4) as pool:
        for model in words["models"]:
            found = list(pool.map(lambda folder, model=model: readers(model, folder), REGIONS.values()))
            every = set.intersection(*found)
            some = set.union(*found) - every
            out[model] = {
                key: [n for n in words["steps"] if n in its] for key, its in (("every", every), ("some", some))
            }
    return out


class Run:
    def __init__(self, folder: Path) -> None:
        self.run = cg.load(folder)

    def ask(self, model: str, key: int, make: Callable, sample: str = "run") -> dict:
        """What `make` makes of the model as it is bound on one chooser."""
        call = self.run.model(model, sample=sample)
        call.only = pl.Series([key])
        return call.each(pl.Series([key]), make)[0]

    def choice(self, model: str, key: int, sample: str = "run") -> dict:
        def make(b) -> dict:
            U = b.utilities()
            has = np.isfinite(U)
            parts = labelled(b, np.where(has, np.arange(b.J), -1))
            return {
                "options": np.broadcast_to(b.option_values(), U.shape)[0].tolist(),
                "probability": [round(p, 5) for p in b.probabilities()[0].tolist()],
                "parts": {
                    label: [round(v, 4) for v in np.where(has, each, 0)[0].tolist()] for label, each in parts.items()
                },
            }

        return self.ask(model, key, make, sample)

    def curve(self, model: str, key: int, at: tuple[str, str], values: list[float]) -> dict:
        """The probabilities if this column held each of these values."""
        found = []
        for value in values:
            with holding(self.run, *at, value):
                found.append(self.ask(model, key, lambda b: b.probabilities()[0].tolist()))
        return {"x": values, "probability": [[round(p, 4) for p in each] for each in found]}

    def times(self, model: str, key: int, label: str, values: list[float]) -> dict:
        """The probabilities if this part of the utility counted so many times as much."""

        def make(b) -> list:
            U = b.utilities()
            part = labelled(b, np.where(np.isfinite(U), np.arange(b.J), -1))[label]
            return [_probabilities(b, U + (v - 1) * np.nan_to_num(part))[0].tolist() for v in values]

        found = self.ask(model, key, make)
        return {"x": values, "probability": [[round(p, 4) for p in each] for each in found]}


def main(run: Path, out: Path) -> None:
    warnings.simplefilter(
        "ignore"
    )  # a later step changed what the model reads: the probabilities below are checked against the log
    r = Run(run)
    logged = pl.concat(
        [
            r.run.log.choices(m).filter(pl.col("key").is_in([HOUSEHOLD, TOUR]))
            for m in ("auto_ownership", "tour_mode_choice")
        ]
    )
    home = r.run.view("households").filter(pl.col("household_id") == HOUSEHOLD).to_dicts()[0]
    zones = r.run.view("zones")
    here = zones.filter(pl.col("zone_id") == home["home_zone_id"]).to_dicts()[0]

    cars = r.choice("auto_ownership", HOUSEHOLD)
    cars["income"], cars["density"] = home["income"], round(here["density_index"], 1)
    cars["by income"] = r.curve("auto_ownership", HOUSEHOLD, ("households", "income"), list(range(0, 150_001, 5_000)))
    cars["by density"] = r.curve("auto_ownership", HOUSEHOLD, ("zones", "density_index"), list(range(0, 61, 2)))

    mode = r.choice("tour_mode_choice", TOUR)
    names = r.run.model("tour_mode_choice").alternatives
    mode["options"], mode["ways"] = names, WAYS
    mode["by fare"] = r.times("tour_mode_choice", TOUR, "fare", [i / 10 for i in range(31)])
    mode["by parking"] = r.times("tour_mode_choice", TOUR, "parking", [i / 20 for i in range(21)])

    work = r.choice("workplace_location", WORKER, sample="all")
    shown = {z["zone_id"]: z for z in zones.to_dicts()}
    work["jobs"] = [int(shown[z]["TOTEMP"]) for z in work["options"]]
    work["home"] = home["home_zone_id"]
    work["chosen"] = r.run.view("persons").filter(pl.col("person_id") == WORKER)["workplace_zone_id"].item()
    steps = used()
    for model, told, key in (("auto_ownership", cars, HOUSEHOLD), ("tour_mode_choice", mode, TOUR), ("workplace_location", work, WORKER)):  # fmt: skip
        row = logged.filter((pl.col("model") == model) & (pl.col("key") == key)).to_dicts()
        if row:
            ours = told["probability"][row[0]["option"]]
            if abs(ours - row[0]["prob"]) > 1e-4:
                raise SystemExit(f"{model}: {ours} here, {row[0]['prob']} in the run")
            told["chosen"] = row[0]["option"]
        (out / f"{model}.json").write_text(
            json.dumps({"used": steps[model], "example": told}, indent=1) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
