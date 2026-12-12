"""Run environment for the ported chain: skims, zones, compiled models, random streams."""
from __future__ import annotations
from dataclasses import dataclass, field
import polars as pl
from choicegraph import DataContext, RandomStreams, compile_model, load_spec
from asim_mtc import inputs
from asim_mtc.common import SPECS


@dataclass
class Env:
    seed: int = 0
    mode: str = "micro"                       # "micro" or "fractional"
    skims: object = None
    lu: pl.DataFrame | None = None
    streams: RandomStreams | None = None
    _models: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)

    @classmethod
    def load(cls, seed=0, mode="micro"):
        sk = inputs.load_skims()
        return cls(seed=seed, mode=mode, skims=sk, lu=inputs.load_land_use(sk), streams=RandomStreams(seed))

    def model(self, name: str):
        if name not in self._models:
            self._models[name] = compile_model(load_spec(SPECS / f"{name}.yaml"))
        return self._models[name]

    def ctx(self, tables: dict, ids: dict, relations: dict | None = None) -> DataContext:
        tables = dict(tables)
        tables.setdefault("zones", self.lu)
        ids = dict(ids)
        ids.setdefault("zones", "zone_id")
        return DataContext(tables=tables, ids=ids, relations=relations or {}, skims=self.skims, zones="zones")
