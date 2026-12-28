"""Letzter Stand der Anlage im RAM und Verdichtung auf Minutenwerte.

Abfragen lesen von hier und nicht vom Wechselrichter, damit kein Client die
eine Modbus-Verbindung belasten kann.
"""
from __future__ import annotations

import time

from solarpegel.plant_store import COUNTERS, POWER

STALE_AFTER_S = 30


class PlantView:
    def __init__(self, on_minute=None):
        self.started_at = time.time()
        self.reading: dict | None = None
        self.on_minute = on_minute
        self._minute: int | None = None
        self._sums: dict = {}
        self._counters: dict = {}

    def note(self, reading: dict) -> None:
        self.reading = dict(reading)
        if self.on_minute is None:
            return
        minute = int(reading["ts"] // 60)
        if minute != self._minute:
            self.close_minute()
            self._minute = minute
        for name, field in POWER.items():
            value = reading.get(field)
            if value is not None:
                total, count = self._sums.get(name, (0.0, 0))
                self._sums[name] = (total + value, count + 1)
        for name, field in COUNTERS.items():
            if reading.get(field) is not None:
                self._counters[name] = reading[field]

    def close_minute(self) -> None:
        if self._minute is not None and self._sums and self.on_minute:
            self.on_minute(self._minute, {k: s / n for k, (s, n) in self._sums.items()} | self._counters)
        self._sums, self._counters = {}, {}

    def age(self, now: float | None = None) -> float | None:
        if self.reading is None:
            return None
        return max(0.0, (now or time.time()) - self.reading["ts"])

    def is_stale(self, now: float | None = None) -> bool:
        age = self.age(now)
        return age is None or age > STALE_AFTER_S
