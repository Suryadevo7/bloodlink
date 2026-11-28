"""FIFO red-cell inventory with age tracking, shared by the generator and the live API.

State is an (n_series, SHELF_LIFE_DAYS) array: column a holds units of age a days.
Daily order of operations (identical offline and online):
  1. start_day(): every unit ages one day, units reaching SHELF_LIFE_DAYS expire
  2. add(): donations enter at age 0
  3. use(): demand is served oldest-first; anything not served is unmet demand
"""
from __future__ import annotations

import numpy as np

from .config import HORIZON_DAYS, SHELF_LIFE_DAYS


class AgedInventory:
    def __init__(self, initial: np.ndarray):
        initial = np.asarray(initial, dtype=np.int64)
        assert initial.ndim == 2 and initial.shape[1] == SHELF_LIFE_DAYS
        self.hist = initial.copy()

    @property
    def total(self) -> np.ndarray:
        return self.hist.sum(axis=1)

    def start_day(self) -> np.ndarray:
        expired = self.hist[:, -1].copy()
        self.hist[:, 1:] = self.hist[:, :-1]
        self.hist[:, 0] = 0
        return expired

    def add(self, units: np.ndarray) -> None:
        self.hist[:, 0] += np.asarray(units, dtype=np.int64)

    def use(self, demand: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Serve demand FIFO. Returns (units_used, unmet)."""
        demand = np.asarray(demand, dtype=np.int64)
        oldest_first = self.hist[:, ::-1]
        cum = np.cumsum(oldest_first, axis=1)
        avail = cum[:, -1]
        used = np.minimum(demand, avail)
        remaining_cum = np.maximum(cum - used[:, None], 0)
        new_oldest_first = np.diff(remaining_cum, axis=1, prepend=0)
        self.hist = new_oldest_first[:, ::-1].copy()
        return used, demand - used

    def expiring_within(self, days: int = HORIZON_DAYS) -> np.ndarray:
        """Units that will expire at the start of one of the next `days` days."""
        return self.hist[:, SHELF_LIFE_DAYS - days:].sum(axis=1)
