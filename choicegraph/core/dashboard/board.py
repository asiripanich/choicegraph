"""Several runs beside a base, under one set of filters: what the Compare screen shows and `choicegraph compare A,B` prints.

`Board.view` answers one question at a time, as plain values for JSON:

    base, columns         what is beside each other: the base's name, and each run beside it, in the order they were asked for
    refused, cannot       run -> why it is not there: it is of other people (ask for it `anyway`), or no filter reaches it
    warned                run -> what to know of one that is there all the same
    filters, segment      the filters it is under, table -> expression, and the saved segment they are, if they are one
    segments              the saved ones
    levels                a table of households each, from the top: its rows, how many the filters keep in the base, its own filter
    heads, panels         the tables of one number, and the others: see `_panel`
    left_out              model -> why it has no panel
    command               the command that prints the same; None when the filters have no name yet

A change is the run's value less the base's. Runs of several seeds are taken seed by seed, and a change then is the mean over
the seeds, with the range it lies in 95 times in 100 (core.saved.seeds). `clear`: the range leaves out zero.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

import polars as pl

from ...errors import SpecError
from ..compare import mean_of, other_people, side_by_side
from ..saved import runs as saved_runs, seeds
from ..saved.results import Results, key_columns, value_shown
from ..settings import segments
from ..settings.local import runs_folder
from ..settings.project_decl import ProjectDecl
from .index import Index, Table
from .levels import above
from .panels import Panel

FEW = 500  # a change of fewer rows than this may well be chance: the screen fades it
ENDS = ("base", "scenario", "change", "low", "high")


class Board:
    """The runs of one project. It keeps the runs it has read, so a second question about them is quick."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._open: dict[Path, Index] = {}

    # ---------------------------------------------------------------- questions
    def runs(self) -> list[dict]:
        """Every finished run of the project: its name, its kind (run, seeds or study), its scenario and what it is of."""
        out = []
        for folder in sorted(runs_folder(self.root).iterdir()):
            if seeds.is_seeds(folder):
                done = seeds.finished(folder)
                if done:
                    meta = saved_runs.read(next(iter(done.values())))
                    out.append(self._about(folder.name, "seeds", meta, f"{len(done)} seeds"))
            elif (folder / "run.json").is_file():
                meta = saved_runs.read(folder)
                if meta.get("status") == "finished":
                    out.append(self._about(folder.name, "run", meta, f"seed {meta.get('seed')}"))
        return out

    def _about(self, name: str, kind: str, meta: dict, luck: str) -> dict:
        rates = {t: r for t, r in (meta.get("sample_rates") or {}).items() if r != 1}
        whole = ", ".join(f"{100 * r:.3g}% of {t}" for t, r in rates.items()) or "all households"
        kept = bool(meta.get("saved_run", True))
        return {
            "name": name,
            "kind": kind,
            "scenario": meta.get("scenario"),
            "ended": meta.get("ended"),
            "about": f"{whole}, {luck}",
            "filters": kept,  # whether any filter reaches it; else only the segments worked out as it ended
        }

    def view(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str] | None = None,
        anyway: Collection[str] = (),
    ) -> dict:
        """These runs beside the base, under the filters (table -> expression)."""
        filters = dict(filters or {})
        named = {name: self._seeds(name) for name in dict.fromkeys([base, *runs])}
        refused: dict[str, str] = {}
        warned: dict[str, str] = {}
        pairs: dict[str, dict[int, tuple[Path, Path]]] = {}
        for name in dict.fromkeys(runs):
            if name == base:
                continue
            both, notes = self._paired(named[base], named[name], base, name)
            why = "" if not both else other_people(*(Results.of(f, "the dashboard") for f in next(iter(both.values()))))
            if not both or (why and name not in anyway):
                refused[name] = why or notes[0]
                continue
            if why or notes:
                warned[name] = "; ".join([*([why] if why else []), *notes])
            pairs[name] = both
        first = self._index(next(iter(named[base].values())))
        tables: dict[Path, dict[str, Table]] = {}
        without = self._skipped([f for both in pairs.values() for pair in both.values() for f in pair])

        def of(folder: Path) -> dict[str, Table]:
            if folder not in tables:
                index = self._index(folder)
                tables[folder] = index.tables(index.masks(filters, without))
            return tables[folder]

        ours = [of(folder) for folder in named[base].values()]
        heads: list[dict] = []
        panels: list[dict] = []
        for name, panel in first.shown.shown.items():
            sides = {run: [(of(a).get(name), of(b).get(name)) for a, b in both.values()] for run, both in pairs.items()}
            made = self._panel(first, panel, [t[name] for t in ours], sides, filters)
            (heads if made.pop("one") else panels).append(made)
        have = segments.read(ProjectDecl.load(self.root).chain)
        named_as = next((n for n, s in have.items() if s.filters == filters), None) if filters else None
        listed = {r["name"]: r for r in self.runs()}
        columns = [
            {"name": n, "run": n, "n": len(both), **{k: listed[n][k] for k in ("kind", "scenario", "about")}}
            for n, both in pairs.items()
        ]
        command = f"choicegraph compare {','.join(pairs)} --base {base}" if pairs else None
        if command and filters:
            command = f"{command} --segment {named_as}" if named_as else None
        return {
            "base": base,
            "columns": columns,
            "refused": refused,
            "cannot": {},
            "warned": warned,
            "filters": filters,
            "segment": named_as,
            "segments": [{"name": n, "description": s.description, "filters": s.filters} for n, s in have.items()],
            "levels": self._levels(first, filters, without),
            "heads": heads,
            "panels": panels,
            "left_out": first.shown.left_out,
            "command": command,
        }

    def folders(self, name: str) -> list[Path]:
        """The folders of the runs behind a name: its own, or that of each seed."""
        return list(self._seeds(name).values())

    def index(self, folder: Path) -> Index:
        """The rows of a run, read the first time it is asked for."""
        return self._index(folder)

    def save(self, base: str, runs: Sequence[str], segment: str | None = None, anyway: Collection[str] = ()) -> Path:
        """Write the tables of these runs beside the base, and return the folder."""
        from ..compare import FOLDER, compare

        if segment is not None:
            raise SpecError("the tables of a segment can't be saved yet")
        for name in runs:
            folder = saved_runs.run_folder(self.root, name)
            compare(folder, saved_runs.run_folder(self.root, base), anyway=name in anyway).write(folder / FOLDER)
        return saved_runs.run_folder(self.root, runs[0]) / FOLDER

    # ---------------------------------------------------------------- the parts of a view
    def _levels(self, index: Index, filters: Mapping[str, str], without: set[int]) -> list[dict]:
        kept = index.rows(index.masks(filters, without))
        return [
            {
                "table": table,
                "parent": level.parent,
                "kept": kept[table][0],
                "rows": kept[table][1],
                "filter": filters.get(table),
                "narrowed_by": [t for t in above(index.tree, table)[1:] if t in filters],
            }
            for table, level in index.tree.items()
        ]

    def _panel(
        self,
        index: Index,
        panel: Panel,
        base: list[Table],
        runs: Mapping[str, Sequence[tuple[Table | None, Table | None]]],
        filters: Mapping[str, str],
    ) -> dict:
        """One table: what it is, the rows behind it, and a row for each alternative with the base's value, each run's, and
        each run's change."""
        s = panel.summary
        keys = key_columns(s if s.kind != "python" else None, *(t.frame for t in base))
        zero = s.kind != "python"
        own = _together([(t, t) for t in base], keys, zero)
        value = value_shown([c.removesuffix("_change") for c in own.columns if c.endswith("_change")], s.stat)
        beside = {
            run: _together([(a, b) for a, b in both if a is not None and b is not None], keys, zero)
            for run, both in runs.items()
            if any(a is not None and b is not None for a, b in both)
        }
        rows: dict[tuple, dict] = {}
        for run, df in {"": own, **beside}.items():
            for r in df.iter_rows(named=True):
                at = tuple(r[k] for k in keys)
                row = rows.setdefault(
                    at, {"key": [_plain(k) for k in at], "label": _label(panel, keys, at), "values": {}, "changes": {}}
                )
                if not run:
                    row["values"][BASE_SIDE] = _plain(r[f"{value}_base"])
                    continue
                row["values"][run] = _plain(r[f"{value}_scenario"])
                low, high = _number(r.get(f"{value}_low")), _number(r.get(f"{value}_high"))
                change = _number(r[f"{value}_change"])
                clear = low is not None and high is not None and (low > 0 or high < 0)
                row["changes"][run] = {"change": change, "low": low, "high": high, "clear": clear}
        found = list(rows.values())
        for row in found:
            row["values"].setdefault(BASE_SIDE, 0.0 if zero else None)
            if panel.groups:
                row["group"] = panel.groups.get(row["key"][-1])
        counts = [t.rows for t in base]
        behind = None if None in counts else round(sum(c or 0 for c in counts) / len(counts))
        levels = [] if s.table not in index.tree else above(index.tree, s.table)
        return {
            "name": panel.name,
            "package": panel.package,
            "step": panel.step,
            "stage": panel.stage,
            "table": s.table,
            "kind": s.kind,
            "value": value,  # share, count, sum, mean, min or max
            "rows": behind,
            "few": behind is not None and behind < FEW,
            "narrowed": all(t.narrowed for t in base),
            "not_narrowed_by": [t for t in filters if t not in levels] if levels else list(filters),
            "alternatives": found,
            "groups": [],
            "biggest": {run: big for run in runs if (big := _biggest(found, run)) is not None},
            "one": len(found) == 1 and not keys,
        }

    # ---------------------------------------------------------------- runs on disk
    def _seeds(self, name: str) -> dict[int, Path]:
        """seed -> the run's folder: one of a plain run, and those that finished of a folder of seeds."""
        folder = saved_runs.run_folder(self.root, name)
        if seeds.is_seeds(folder):
            return seeds.finished(folder)
        if not (folder / "run.json").is_file():
            raise SpecError(f"there is no saved run {name!r}")
        return {int(saved_runs.read(folder).get("seed") or 0): folder}

    @staticmethod
    def _paired(
        base: dict[int, Path], run: dict[int, Path], base_name: str, name: str
    ) -> tuple[dict[int, tuple[Path, Path]], list[str]]:
        """seed -> (the base's run, this run's) for the seeds of both, and a line about the others."""
        both = {k: (base[k], run[k]) for k in base if k in run}
        if len(base) == len(run) == 1 and not both:  # one run each, of two seeds: other_people says so
            return {0: (next(iter(base.values())), next(iter(run.values())))}, []
        left = sorted({*base, *run} - set(both))
        if not left:
            return both, []
        return both, [f"seeds {seeds.told(left)} are in one of {base_name} and {name} only, and are left out"]

    def _index(self, folder: Path) -> Index:
        if folder not in self._open:
            self._open[folder] = Index.open(folder)
        return self._open[folder]

    @staticmethod
    def _skipped(folders: list[Path]) -> set[int]:
        """The households that any of these runs left out, which are left out of all of them."""
        return set().union(*(Results.of(f, "the dashboard").skipped() for f in dict.fromkeys(folders)))


BASE_SIDE = ""  # what a row's values call the base's: a run may be called base


def _together(pairs: Sequence[tuple[Table, Table]], keys: list[str], zero: bool) -> pl.DataFrame:
    """The base's table and the run's side by side, as the mean over the pairs (one for each seed)."""
    frames = [side_by_side(a.frame, b.frame, keys, zero=zero) for a, b in pairs]
    return frames[0] if len(frames) == 1 else mean_of(frames, zero=zero)


def _biggest(rows: list[dict], run: str) -> dict | None:
    """The alternative whose clear change in this run is the largest, or None when no change is clear."""
    clear = [r for r in rows if r["changes"].get(run, {}).get("clear")]
    if not clear:
        return None
    row = max(clear, key=lambda r: abs(r["changes"][run]["change"]))
    return {"key": row["key"], "label": row["label"], "change": row["changes"][run]["change"], "clear": True}


def _label(panel: Panel, keys: list[str], at: tuple) -> str:
    """What a row is called: its alternative, or from where to where a bin goes."""
    named = dict(zip(keys, at, strict=True))
    parts = []
    if "lo" in named and "hi" in named:
        lo, hi = named.pop("lo"), named.pop("hi")
        parts = [f"{lo:g} and more" if math.isinf(hi) else f"{lo:g} to {hi:g}"]
    return ", ".join([*(panel.text.get(v, str(v)) for v in named.values()), *parts])


def _number(x: float | None) -> float | None:
    """A number JSON has, or None."""
    return x if x is not None and math.isfinite(x) else None


def _plain(x: object) -> object:
    """A value JSON has: no NaN or infinity."""
    if isinstance(x, float) and not math.isfinite(x):
        return "inf" if x > 0 else None
    return x
