"""A finished ActivitySim run, read from its output folder: the tables as they stood before and after every step.

    run = AsimRun(folder)
    run.steps                    # ["initialize_landuse", ..., "trip_mode_choice", ...]
    run.table("tours", 12)       # the tours after step 12, zones with their own numbers; None before there are any
    run.changed(12)              # the tables that step 12 changed

ActivitySim keeps a Parquet file of each table for each step that wrote it, in pipeline.parquetpipeline, and
checkpoints.parquet says which file holds which table after which step. A run that did not keep them, or that several
processes shared, is refused with the settings to change (`AsimRun`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from functools import cached_property
from pathlib import Path

import polars as pl

from choicegraph.errors import DataError

PIPELINE = "pipeline.parquetpipeline"
LOG = "activitysim.log"
ZONE_LISTS = ("school_destinations",)  # text columns with the zones of several children, 12_8
_RUNNING = re.compile(r"#run_model running step (\S+)")
_SETTING = re.compile(r"SETTING (\w+): (.*)")
# a model's line of how many choose, a location model's for each segment (Running school_location.i1.simulate.university
# with 265 persons); not those of a sample or of logsums, nor those of the debug level
_CHOOSERS = re.compile(r"^(?!.* DEBUG ).*Running (\w+)(?:\.i\d+\.simulate\.\S+)? with (\d+) (?!rows)[^\d\n]*$", re.M)
_MATCHED = "trip modes of school escortees to match their chauffeur"


class AsimRun:
    """The tables of an ActivitySim 1.6 run after each of its steps."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.pipeline = self.folder / PIPELINE if (self.folder / PIPELINE).is_dir() else self.folder
        listed = self.pipeline / "checkpoints.parquet"
        if not listed.is_file():
            raise DataError(
                f"{self.folder} has no {PIPELINE}/checkpoints.parquet, so it is not the output folder of an ActivitySim "
                f"1.6 run that kept its tables. Run ActivitySim with these settings.yaml lines and give the folder it "
                f"writes to: checkpoints: True, checkpoint_format: parquet, multiprocess: False"
            )
        made = pl.read_parquet(listed)
        self.steps: list[str] = made["checkpoint_name"].to_list()
        tables = [c for c in made.columns if c not in ("checkpoint_name", "timestamp")]
        # after each step: table -> the step whose file holds it ("" and null: not there yet)
        self._files = [{t: r[t] for t in tables if r[t]} for r in made.iter_rows(named=True)]
        self._log = self._read_log()
        self._settings = dict(_SETTING.findall(self._log))
        self._refuse_what_cannot_be_read()
        self._read: dict[tuple[str, str], pl.DataFrame] = {}
        self._zones = self._own_zone_numbers()

    # ---------------------------------------------------------------- how the run was made
    def _read_log(self) -> str:
        out = self.pipeline.parent
        for log in (out / LOG, out / "log" / LOG):  # ActivitySim writes its logs to a folder log/, if there is one
            if log.is_file():
                return log.read_text(encoding="utf-8", errors="replace")
        return ""

    def _refuse_what_cannot_be_read(self) -> None:
        if self._settings.get("multiprocess") == "True" or any(s.startswith("mp_") for s in self.steps):
            raise DataError(
                f"{self.folder}: several processes shared this ActivitySim run, so its tables are not kept after every "
                f"step. Run it with multiprocess: False in settings.yaml (or without -m)"
            )
        if self._settings.get("use_explicit_error_terms") == "True":
            raise DataError(
                f"{self.folder}: this ActivitySim run chose with explicit error terms, whose random numbers this command "
                f"does not make. Run it with use_explicit_error_terms: False in settings.yaml"
            )
        ran = list(dict.fromkeys(_RUNNING.findall(self._log)))
        lost = [s for s in ran if s not in self.steps]
        if lost or len(self.steps) < 2:
            which = f" (none after {', '.join(lost[:3])}{' and others' if len(lost) > 3 else ''})" if lost else ""
            raise DataError(
                f"{self.pipeline}: this ActivitySim run did not keep its tables after every step{which}. Run it with "
                f"checkpoints: True in settings.yaml"
            )

    @property
    def shadow_prices(self) -> bool | None:
        """Whether its location models used shadow prices: it keeps a table of them, if the configs name one, and logs how
        well they fit after each iteration. None where neither says."""
        if "shadow_pricing - check_fit" in self._log or any("shadow_price" in t for held in self._files for t in held):
            return True
        return False if _RUNNING.search(self._log) else None

    @property
    def matched_modes(self) -> bool:
        """Whether its trip_mode_choice set out to give the escorted children the mode of their driver
        (FORCE_ESCORTEE_CHAUFFEUR_MODE_MATCH), as its log says."""
        return _MATCHED in self._log

    @cached_property
    def _choosers(self) -> dict[str, dict[str, int]]:
        _, *parts = _RUNNING.split(self._log)  # the text before the first step, then the name and the text of each
        out: dict[str, dict[str, int]] = {}
        for step, text in zip(parts[::2], parts[1::2]):
            counts = out[step] = {}
            for model, n in _CHOOSERS.findall(text):
                counts[model] = counts.get(model, 0) + int(n)
        return out

    def choosers(self, step: str, column: str) -> int | None:
        """How many had the choice to make that a step writes to this column, as the log says; None where it does not."""
        counts = {model.replace("_simulate", ""): n for model, n in self._choosers.get(step, {}).items()}
        return next(iter(counts.values())) if len(counts) == 1 else counts.get(column)

    def unsaid(self) -> list[str]:
        """What only the log can say of the run, and does not."""
        escorting = any("escort_bundles" in held for held in self._files)
        known = {
            "how many chose in each model": any(self._choosers.values()),
            "whether several processes shared the run": "multiprocess" in self._settings,
            "whether it chose with explicit error terms": "use_explicit_error_terms" in self._settings,
            "whether it used shadow prices": self.shadow_prices is not None,
            "whether it matched the modes of children and drivers": not escorting or bool(_RUNNING.search(self._log)),
        }
        return [what for what, is_known in known.items() if not is_known]

    # ---------------------------------------------------------------- tables
    def before(self, step: str) -> int:
        """The place of the step before `step`: the tables it found."""
        return self.steps.index(step) - 1

    def written(self, at: int) -> set[str]:
        """The tables that the step at this place wrote."""
        return {t for t, step in self._files[at].items() if step == self.steps[at]}

    def changed(self, at: int) -> set[str]:
        """Those of them that it left with other rows, columns or values than it found."""
        out = set()
        for name in self.written(at):
            old, new = self._files[at - 1].get(name) if at else None, self.steps[at]
            if old is None or not (self._file(name, old).is_file() and self._file(name, new).is_file()):
                out.add(name)
                continue
            before, after = (pl.read_parquet(self._file(name, step), hive_partitioning=False) for step in (old, new))
            if before.height != after.height or set(after.columns) - set(before.columns):
                out.add(name)
            elif any(not after[c].equals(before[c]) for c in after.columns):
                out.add(name)
        return out

    def table(self, name: str, at: int) -> pl.DataFrame | None:
        """The table as it stood after the step at this place; None where there was none yet. Its key, the pandas index,
        comes first."""
        step = self._files[at].get(name) if at >= 0 else None
        if step is None:
            return None
        if (name, step) not in self._read:
            for old in [k for k in self._read if k[0] == name][:-2]:  # a step looks at two states of a table
                del self._read[old]
            self._read[name, step] = self._load(name, step)
        return self._read[name, step]

    def _file(self, name: str, step: str) -> Path:
        return self.pipeline / name / f"{step}.parquet"

    def _load(self, name: str, step: str) -> pl.DataFrame:
        file = self._file(name, step)
        if not file.is_file():
            raise DataError(f"{file} is missing, though checkpoints.parquet names it: copy the whole output folder")
        df = pl.read_parquet(file, hive_partitioning=False)
        about = json.loads(pl.read_parquet_metadata(file).get("pandas", "{}"))
        index = [c for c in about.get("index_columns", []) if isinstance(c, str) and c in df.columns]
        df = df.select(*index, pl.exclude(index)).with_columns(
            pl.selectors.categorical().cast(pl.String), pl.selectors.enum().cast(pl.String)
        )
        df = df.rename({c: c.replace(".", "_") for c in df.columns})  # vehicle_occup_3.5: names here have no dots
        return self.with_own_zones(df, zone_columns(df.columns))

    def _own_zone_numbers(self) -> pl.DataFrame | None:
        """ActivitySim numbers the zones 0, 1, ... while it runs: the number each had in the land use file."""
        self._zones = None  # the land use is read with the numbers it holds
        land = next((t for at in range(len(self.steps)) if (t := self.table("land_use", at)) is not None), None)
        if land is None or "_original_zone_id" not in land.columns:
            return None
        self._read.clear()
        return land.select(pl.col(land.columns[0]).alias("_in"), pl.col("_original_zone_id").alias("_own"))

    def with_own_zones(self, df: pl.DataFrame, columns: list[str]) -> pl.DataFrame:
        """df with these columns' zones numbered as in the land use file; what is no zone (-1) stays."""
        zones = self._zones
        if zones is None:
            return df
        listed = [c for c in columns if c in ZONE_LISTS]
        new = zones.select(pl.col("_in").cast(pl.String), pl.col("_own").cast(pl.String))
        each = pl.element().replace(new["_in"], new["_own"])
        df = df.with_columns(pl.col(c).cast(pl.String).str.split("_").list.eval(each).list.join("_") for c in listed)
        held = [c for c in columns if df[c].dtype.is_numeric()]
        whole = df.with_columns(pl.col(c).fill_nan(None).cast(pl.Int64) for c in held)
        return whole.with_columns(
            pl.col(c).replace_strict(zones["_in"], zones["_own"], default=pl.col(c), return_dtype=pl.Int64)
            for c in held
        )


def zone_columns(columns: Iterable[str]) -> list[str]:
    """The columns of an ActivitySim table that hold zones, by their names (as its recode_columns does)."""
    named = ("origin", "destination", "zone_id", "parking_zone", "pnr_zone", *ZONE_LISTS)
    return [c for c in columns if c in named or (c.endswith("_zone_id") and c != "_original_zone_id")]
